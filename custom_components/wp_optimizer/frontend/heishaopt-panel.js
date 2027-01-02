/* HeishaOpt sidebar panel (custom element <heishaopt-panel>), served by the integration (ha/panel.py).
 * Plain JavaScript, no build step and no CDN: the charts use the vendored uPlot (vendor/, MIT licence).
 * Data: the `hass` object the panel gets (states, history, statistics, services) and the websocket command
 * wp_optimizer/panel_data (sources in use, entity ids by key, the large attributes).
 * Layout: status block and banner, then tabs. Every time graph shares one zoomable time axis (presets, drag-select,
 * Ctrl/⌘ + wheel or pinch, double-click resets; remembered per browser) and one crosshair. */
(function () {
  'use strict';
  const TAG = 'heishaopt-panel';
  if (customElements.get(TAG)) return;

  // ------------------------------------------------------------------ helpers
  const H = 3600, D = 86400;
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = (v) => { if (v === null || v === undefined || v === '' || typeof v === 'boolean') return null; const f = Number(v); return Number.isFinite(f) ? f : null; };
  const isoS = (v) => { if (v == null) return null; if (typeof v === 'number') return v > 1e11 ? v / 1000 : v; const t = Date.parse(v); return Number.isFinite(t) ? t / 1000 : null; };
  const nowS = () => Date.now() / 1000;
  const fx = (v, d = 1) => (v == null || !Number.isFinite(+v)) ? '–' : (+v).toFixed(d);
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  // the hybrid's second heat source by its glossary name (GLOSSARY.md: Hybrid boiler, Electric element, Pellet stove, Airco);
  // '{src}' in a label, chip or setting name becomes the configured kind's name
  const SRC_KINDS = { gas_boiler: ['Hybrid boiler', 'mdi:fire', 'm³'], electric_element: ['Electric element', 'mdi:flash', null], pellet_stove: ['Pellet stove', 'mdi:fireplace', 'kg'], airco: ['Airco', 'mdi:air-conditioner', null] };
  const SRC = { kind: null, name: 'Second heat source', icon: 'mdi:fire', fuel: null };
  function setSrc(kind) { const k = SRC_KINDS[kind]; Object.assign(SRC, k ? { kind, name: k[0], icon: k[1], fuel: k[2] } : { kind: null, name: 'Second heat source', icon: 'mdi:fire', fuel: null }); }
  // the panel's language (Dutch, German, French, Polish, Danish, else English): Home Assistant's own (hass.locale.language), unless this browser
  // chose another on the Settings tab ('heishaopt.lang': 'en' | 'nl' | 'de' | 'fr' | 'pl' | 'da'). The texts are in English in the code; a
  // dictionary per language (frontend/i18n/<lang>.json: {English: translation}) is looked up wherever text is shown:
  // T() in h(), sv(), md() and L(). A text without a translation stays English.
  const LANGS = { en: 'English', nl: 'Nederlands', de: 'Deutsch', fr: 'Français', pl: 'Polski', da: 'Dansk' };
  // the currency: Home Assistant's own (panel_data currency, ha/currency.py); the texts and units are written with €
  const CUR = { sign: '€', sub: 'ct', after: false };   // after: the sign stands after the amount (1.29 zł)
  const CU = (s) => typeof s === 'string' && CUR.sign !== '€' ? s.split('€').join(CUR.sign) : s;
  const I18N = { lang: 'en', d: null };
  const T = (s) => {
    if (!I18N.d || typeof s !== 'string' || !s) return CU(s);
    const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(s), t = I18N.d[m[2]];
    return CU(t == null || t === '' ? s : m[1] + t + m[3]);
  };
  const L = (t, p) => typeof t === 'function' ? L(p ? t(p) : '') : typeof t === 'string' ? T(t).split('{src}').join(T(SRC.name)) : t;
  // the integration's status messages (sensor.wpo_health's state and *reduced*, the plan status: coordinator.py,
  // plan/replan.py, plan/forecast.py, history/fit_run.py) come in English with names, times and numbers in them. They
  // are translated here: a fixed text through T, the others by pattern (the template's @1, @2 take the parts, which
  // are translated in turn). An unknown message stays English. Keep in step with the Python texts.
  const MSG_FIXED = ['no estimate yet (needs circulation with the compressor off and the exchanger sensor)',
    'not run yet', 'mode is off', 'no plan', 'defrost state unknown: water target left unchanged',
    'compressor running judged from heat output', 'house heat power unavailable: HeishaMon heat sensor used',
    'heat output unavailable: bias correction pauses', 'power consumption unavailable: measured COP pauses',
    'no weather forecast and no outdoor reading', 'no price sensor (dynamic tariff): set one, or a fixed or two-rate tariff',
    'no plan: the minimum times are too long together, choose shorter ones (heat pump, hot water or second heat source)',
    'no steps (prices or weather missing)', 'start-up: fitting the models (1-3 min), then the first plan',
    'start-up: fitting the models (1-3 min), then the first new plan', 'start-up: computing the first plan (2-5 min)',
    'no outdoor temperature: Open-Meteo unreachable and the heat pump\'s outdoor sensor unavailable',
    'no outdoor temperature: set the home location in Home Assistant and the heat pump\'s outdoor sensor unavailable',
    'no weather forecast (current values held)', 'fixed tariff', 'tariff with two rates', 'price forecast unavailable', 'no prices from EpexPredictor yet', 'price forecast needs a price zone (Reconfigure)',
    'off: no Model, no plan', 'selected by hand', 'auto: no model sensor configured', 'this heat pump (model unknown)',
    'no fitted model loaded',
    // a setting refused (ha/panel_settings.py)
    'the hot-water hours are too short: no full quarter hour (such as 12:00 to 12:15) fits in them; the same time in both means any hour',
    // HeishaOpt's rules on HeishaMon (heatpump/rules_delivery.py)
    'Install the rules only with HeishaOpt in mode on (the fallback in them steers the heat pump when no new water target comes).',
    'Zone 1 runs on a room thermostat: the fallback in the rules would write a water temperature as the wanted room temperature. Set zone 1 to water temperature on the heat pump first.',
    'HeishaOpt is not running; try again once it runs.',
    'HeishaMon\'s address is not known; it is set during setup: Settings → Devices & services → HeishaOpt → Reconfigure (More settings → HeishaMon address).',
    'HeishaMon did not answer.',
    'HeishaMon holds other rules: confirm backing them up and overwriting them.',
    'Read back: the same as sent',
    'Read back: different from what was sent',
    'Rules running (rules/state): yes',
    'Rules running (rules/state): no',
    'Rules running (rules/state): not seen (no MQTT in Home Assistant?)',
    'HeishaMon kept other rules (it falls back to its old rules when new ones do not parse; see its log)',
    'HeishaMon reports no rules running (rules/state 0)',
    // the steering's reasons and its list (heatpump/water_target.py, check_control.py, controller.py), why a day is not
    // compared (history/saving.py) and the last fit (history/fit_run.py, models/fit.py)
    T('minimum'),
    'planned off',
    'minimum load: just below outlet',
    'minimum load: step-down pause at the hold',
    'stepping down to minimum load',
    'start: outlet + boost',
    'just started: waiting for the frequency, the target stays',
    'defrost (or defrost state unknown): leave the target unchanged',
    'outlet temperature unavailable',
    'heartbeat (kept)', 'set again: the heat pump did not get it',
    'no valid plan: fallback target',
    'pause ended by you (Resume steering)',
    'Heater on outdoor temp',
    'Tank target',
    'Force DHW',
    'switch on',
    'switch off (planned off)',
    'backup heater free',
    'backup heater blocked',
    'Force DHW reset',
    'the second heat source ran (not compared)',
    'too little heating outside hot water to check the model',
    'air at the unit: too few hours, the values in use are kept',
    'house: no wind readings, the wind term is left out',
    // too cold and not heated (heatpump/cold_room.py)
    'the heat pump is switched off',
    'the heat pump is on DHW only',
    'the heat pump is set to cooling',
    'the test mode is on',
    'steering is paused after a change by someone else',
    'the heat pump is heating the tank for hot water',
    'there is no valid plan',
    'the power limit leaves too little for the heat pump',
    'not known, the heat pump does not start'];
  const MSG_PAT = [
    [/^the tank target cannot be higher than (\d+) °C: your heat pump heats the tank no further by itself$/, 'the tank target cannot be higher than @1 °C: your heat pump heats the tank no further by itself'],
    [/^the Tank floor cannot be lower than (\d+) °C: below that the heat pump starts by itself \(40 °C less its reheat delta\)$/, 'the Tank floor cannot be lower than @1 °C: below that the heat pump starts by itself (40 °C less its reheat delta)'],
    [/^plan stale or missing: ([\s\S]*)$/, 'plan stale or missing: @1'],
    [/^restored plan from (\d\d:\d\d) in use; ([\s\S]*)$/, 'restored plan from @1 in use; @2'],
    [/^restored plan from (\d\d:\d\d), in use until the first new plan$/, 'restored plan from @1, in use until the first new plan'],
    [/^start-up: the room temperature settles \((\d+) min\), then the models are fitted and the first new plan follows$/, 'start-up: the room temperature settles (@1 min), then the models are fitted and the first new plan follows'],
    [/^start-up: the room temperature settles \((\d+) min\), then the models are fitted and the first plan follows$/, 'start-up: the room temperature settles (@1 min), then the models are fitted and the first plan follows'],
    [/^Open-Meteo unreachable: planning on its forecast of (.+)$/, 'Open-Meteo unreachable: planning on its forecast of @1'],
    [/^no weather forecast: outdoor from (.+), held flat$/, 'no weather forecast: outdoor from @1, held flat'],
    [/^no home location in Home Assistant: outdoor from (.+), held flat$/, 'no home location in Home Assistant: outdoor from @1, held flat'],
    [/^room temperature unavailable \((.+)\)$/, 'room temperature unavailable (@1)'],
    [/^no price list found in the attributes of (.+)$/, 'no price list found in the attributes of @1'],
    [/^only (\d+) steps with a known price$/, 'only @1 steps with a known price'],
    [/^not supported: ([\s\S]*)$/, 'not supported: @1'],
    [/^the fitted model of (\S+) is not loaded yet \(([\s\S]*)\)$/, 'the fitted model of @1 is not loaded yet (@2)'],
    [/^no feasible action at step (\d+)$/, 'no feasible action at step @1'],
    [/^auto: model '(.*)' is not supported \(no fitted model for it\)$/, 'auto: model \'@1\' is not supported (no fitted model for it)'],
    [/^auto: (\S+) reports (.*)$/, 'auto: @1 reports @2'],
    [/^(\S+) is not supported \(not in the Model catalogue\)$/, '@1 is not supported (not in the Model catalogue)'],
    [/^no fitted model for (.+)$/, 'no fitted model for @1'],
    [/^room too cold and the house is not heated: (.+)$/, 'room too cold and the house is not heated: @1'],
    [/^the heat pump reports error (.+)$/, 'the heat pump reports error @1'],
    [/^error: ([\s\S]*)$/, 'error: @1'],
    [/^fit: ([\s\S]*)$/, 'fit: @1'],
    // HeishaOpt's rules on HeishaMon (heatpump/rules_delivery.py)
    [/^HeishaMon has no rules yet; HeishaOpt sends its rules \((\S+)\) and reads them back\.$/, 'HeishaMon has no rules yet; HeishaOpt sends its rules (@1) and reads them back.'],
    [/^HeishaMon holds HeishaOpt.s rules (.+); they are replaced by (\S+) and read back\.$/, 'HeishaMon holds HeishaOpt\'s rules @1; they are replaced by @2 and read back.'],
    [/^HeishaMon.s rules hold blocks that are not HeishaOpt.s \((.+?)\)\. Installing backs them up into a file (\S+) in your Home Assistant configuration folder and overwrites them; rules are not merged\.$/, 'HeishaMon\'s rules hold blocks that are not HeishaOpt\'s (@1). Installing backs them up into a file @2 in your Home Assistant configuration folder and overwrites them; rules are not merged.'],
    [/^No rules for this heat pump: ([\s\S]*)$/, 'No rules for this heat pump: @1'],
    [/^The rules were not installed: (.+)$/, 'The rules were not installed: @1'],
    [/^The rules that were there: backed up to (.+)$/, 'The rules that were there: backed up to @1'],
    [/^Problem: ([\s\S]*)$/, 'Problem: @1'],
    // the pump calibration stopped: the max duty is only a cap (heatpump/pump_live.CAP_HINT)
    [/^(\d\d-\d\d \d\d:\d\d): stopped \(the pump does not follow the max pump duty while the compressor is off\); the curve is unchanged; the heat pump sets the pump speed itself: the max pump duty is only an upper limit here$/, '@1: stopped (the pump does not follow the max pump duty while the compressor is off); the heat pump sets the pump speed itself: the max pump duty is only an upper limit here'],
    // the water sensors' calibration (history/measured_history.WaterCal: note, advice)
    [/^too little circulation with the compressor off \((\d+) periods of 5 min, (\d+) needed\)$/, 'too little circulation with the compressor off (@1 periods of 5 min, @2 needed)'],
    [/^estimate (\S+) K not used: with it the outlet would still be (\S+) K above what the condenser can give \(check the high-pressure and exchanger sensors\)$/, 'estimate @1 K not used: with it the outlet would still be @2 K above what the condenser can give (check the high-pressure and exchanger sensors)'],
    [/^(water readings .+); a change on (\d+) day\(s\)$/, '@1; a change on @2 day(s)'],
    [/^water readings (\S+) K against the exchanger sensor \((\d+) periods of circulation over (\d+) days\)$/, 'water readings @1 K against the exchanger sensor (@2 periods of circulation over @3 days)'],
    [/^inlet and outlet read (\S+) K against the exchanger sensor: .+ lower both .+ offset by (\S+) K \(the same amount.+$/, 'inlet and outlet read @1 K against the exchanger sensor: in the heat pump\'s maintenance menu (Back + Confirm + Right, 5 s → Sensor setup) lower both the inlet\'s and the outlet\'s offset by @2 K (the same amount, so ΔT and the heat stay right); it changes the heat pump\'s own control, so afterwards press Fit now and Apply'],
    [/^inlet and outlet read (\S+) K against the exchanger sensor: .+ raise both .+ offset by (\S+) K \(the same amount.+$/, 'inlet and outlet read @1 K against the exchanger sensor: in the heat pump\'s maintenance menu (Back + Confirm + Right, 5 s → Sensor setup) raise both the inlet\'s and the outlet\'s offset by @2 K (the same amount, so ΔT and the heat stay right); it changes the heat pump\'s own control, so afterwards press Fit now and Apply'],
    [/^Heater on outdoor temp \(try (\d+): not taken by the heat pump, the next try in (\d+) h\)$/, 'Heater on outdoor temp (try @1: not taken by the heat pump, the next try in @2 h)'],
    [/^(rising|lowering) to (.+?): finding the check clock$/, 'to @2: the moment of the next check is not known yet'],
    // the steering's reasons and its list, the days not compared and the last fit (see MSG_FIXED); the wrappers first
    [/^([\s\S]+); kept: the outlet within (\S+) K of it$/, '@1; kept: the outlet within @2 K of it'],
    [/^([\s\S]+); backup heater wanted: target outlet \+ (\S+) K to start it$/, '@1; backup heater wanted: target outlet + @2 K to start it'],
    [/^([\s\S]+) \(early for (\d\d:\d\d)\)$/, '@1 (early for @2)'],
    [/^([\s\S]+); pulled back to (\S+) K \(the outlet fell fast\)$/, '@1; pulled back to @2 K (the outlet fell fast)'],
    [/^([\s\S]+); pulled back to (\S+) K \(the outlet rose fast\)$/, '@1; pulled back to @2 K (the outlet rose fast)'],
    [/^start ramp: at the outlet.s hold \(([\s\S]+): ([\d.]+)\)$/, 'start ramp: just below the outlet (@1: @2)'],
    [/^warm-up after a start: at least (\S+) °C \(([\s\S]+): ([\d.]+)\)$/, 'warm-up after a start: at least @1 °C (@2: @3)'],
    [/^min on time: (\d+) min more at minimum load: ([\s\S]+)$/, 'min on time: @1 min more at minimum load: @2'],
    [/^min off time: (\d+) min more off: ([\s\S]+)$/, 'min off time: @1 min more off: @2'],
    [/^pump calibration: ([\s\S]+)$/, 'pump calibration: @1'],
    [/^test (\d+) Hz: ([\s\S]+)$/, 'test @1 Hz: @2'],
    [/^power limit (\d+) W: below the minimum load.s (\d+) W, off: ([\s\S]+)$/, 'power limit @1 W: below the minimum load\'s @2 W, off: @3'],
    [/^start: outlet \+ boost \(kept within (\S+) K\)$/, 'start: outlet + boost (kept within @1 K)'],
    [/^planned flow ([\d.]+)$/, 'planned flow @1'],
    [/^step-down pause at the hold \(planned flow ([\d.]+)\)$/, 'step-down pause just below the outlet (planned flow @1)'],
    [/^stepping down to planned flow ([\d.]+)$/, 'stepping down to planned flow @1'],
    [/^at minimum frequency: just below outlet \(planned flow ([\d.]+)\)$/, 'at minimum frequency: just below outlet (planned flow @1)'],
    [/^rising to (.+?): next check in (\d+) s(?: \(aim kept\))?$/, 'rising to @1: next check in @2 s'],
    [/^rising to (.+?): (\S+) K at the check \(expect (\S+) Hz\)$/, 'rising to @1: @2 K at the check (expect @3 Hz)'],
    [/^rising to (.+?): (\S+) K until the next check \(finding the check clock\)$/, 'rising to @1: @2 K until the next check (finding its moment)'],
    [/^rising to (.+?): a rest at the hold \(stop rule\)$/, 'rising to @1: a short rest just below the outlet, so it does not stop'],
    [/^lowering to (.+?): next check in (\d+) s(?: \(aim kept\))?$/, 'lowering to @1: next check in @2 s'],
    [/^lowering to (.+?): (\S+) K at the check \(expect (\S+) Hz\)$/, 'lowering to @1: @2 K at the check (expect @3 Hz)'],
    [/^lowering to (.+?): (\S+) K until the next check \(finding the check clock\)$/, 'lowering to @1: @2 K until the next check (finding its moment)'],
    [/^lowering to (.+?): a rest at the hold \(stop rule\)$/, 'lowering to @1: a short rest just below the outlet, so it does not stop'],
    [/^holding (.+?): step under way$/, 'holding @1: step under way'],
    [/^holding (.+?): the heat pump goes no lower than (\d+) Hz now$/, 'holding @1: the heat pump goes no lower than @2 Hz now'],
    [/^holding (.+?) \(no target fits\)$/, 'holding @1 (no target fits)'],
    [/^holding ([^:()]+)$/, 'holding @1'],
    [/^heartbeat: unchanged for (\d+) min \(the HeishaMon fallback rules wait for 180 min\)$/, 'heartbeat: unchanged for @1 min, so a small change to show HeishaMon that HeishaOpt still runs'],
    [/^shows (\S+), an earlier value of ours \(not someone else: not paused\)$/, 'shows @1, an earlier value of HeishaOpt itself (not paused)'],
    [/^set to (\S+) by the fallback rules \(not paused\)$/, 'set to @1 by the fallback rules (not paused)'],
    [/^changed by someone else to (\S+): paused for (\S+) min$/, 'changed by someone else to @1: paused for @2 min'],
    [/^only (\d+) % of the day measured$/, 'only @1 % of the day measured'],
    [/^no price for (\d\d:\d\d)$/, 'no price for @1'],
    [/^model and meter disagree \(measured ÷ modelled electricity ([\d.]+)\)$/, 'model and meter disagree (measured ÷ modelled electricity @1)'],
    [/^computation failed: ([\s\S]*)$/, 'computation failed: @1'],
    [/^water and house fitted together: store (\S+) kWh\/K, resistance (\S+) K\/kW, emitters U (\S+) at n (\S+), delay (\S+) h$/, 'water and house fitted together: store @1 kWh/K, resistance @2 K/kW, emitters U @3 at n @4, delay @5 h'],
    [/^start profile: (\d+) clean starts in the 5-minute data \(need (\d+)\)$/, 'start profile: @1 clean starts in the 5-minute data (need @2)'],
    [/^water loop on (\d+) days of 5-minute statistics$/, 'water loop on @1 days of 5-minute statistics'],
    [/^heating water (\S+) kWh\/K from (\S+) h of heating \(water error (\S+) → (\S+) K\)$/, 'heating water @1 kWh/K from @2 h of heating (water error @3 → @4 K)'],
    [/^heating water: (\S+) h of heating, too few \(value in use kept\)$/, 'heating water: @1 h of heating, too few (value in use kept)'],
    [/^emitters U (\S+) at n (\S+) \((fitted, ± \S+) \(leave one day out\); else (.+)\)$/, 'emitters U @1 at n @2 (@3)'],
    [/^emitters U (\S+) at n (\S+) \((.+)\)$/, 'emitters U @1 at n @2 (n not certain yet)'],
    [/^fitted, ± (\S+)$/, 'fitted, ± @1'],
    [/^emitter law not used \((.*)\): the House model on the measured heat$/, 'emitter law not used (@1): the House model on the measured heat'],
    [/^heat measured with house heat power \((\d+) h\), before that HeishaMon × (\S+) \(ratio from (\d+) h with both\)$/, 'heat measured by HeishaOpt (@1 h), before that HeishaMon × @2 (ratio from @3 h with both)'],
    [/^heat measured with heishamon$/, 'heat measured with HeishaMon'],
    [/^water temperatures corrected by (\S+) K in (\d+) h \(sensor offset\)$/, 'water temperatures corrected by @1 K in @2 h (sensor offset)'],
    [/^flow, water and heat from the heat meter in (\d+) h$/, 'flow, water and heat from the heat meter in @1 h'],
    [/^flow corrected for the flow sensor.s zero in (\d+) h \(now (\S+) l\/min\)$/, 'flow corrected for the flow sensor\'s zero in @1 h (now @2 l/min)'],
    [/^(\d+) hours with the boiler on left out$/, '@1 hours with the boiler on left out'],
    [/^weather from Open-Meteo.s history in (\d+) of (\d+) h$/, 'weather from Open-Meteo\'s history in @1 of @2 h'],
    [/^drop after the heat stops (\S+) K from (\d+) off blocks in (\S+) d of 5-minute data \(error (\S+) → (\S+) K\)$/, 'drop after the heat stops @1 K from @2 stops in @3 days (error @4 → @5 K)'],
    [/^drop after the heat stops: (\d+) off blocks, too few \(value in use kept\)$/, 'drop after the heat stops: @1 stops, too few (value in use kept)'],
    [/^house: too little data \((\d+) usable hours, need (\d+)\)$/, 'house: too little data (@1 usable hours, need @2)'],
    [/^tank model: (\d+) Tank runs in (\d+) days$/, 'tank model: @1 Tank runs in @2 days'],
  ];
  const msgT = (m) => {
    if (typeof m !== 'string' || !m) return m;
    const ok = /^ok, ([\d.]+) h((?:, [\s\S]+)?)$/.exec(m);      // a plan: "ok, 48 h" and its notes
    if (ok) return T('ok, @1 h').split('@1').join(ok[1]) + (ok[2] ? ok[2].slice(2).split(', ').map((x) => ', ' + msgT(x)).join('') : '');
    const fh = /^([\d.]+) h on forecast prices$/.exec(m);
    if (fh) return T('@1 h on forecast prices').split('@1').join(fh[1]);
    const own = /^(.+) heats only its own room: planned from ([\d.-]+) °C$/.exec(m);
    if (own) return T('@1 heats only its own room: planned from @2 °C').split('@1').join(own[1]).split('@2').join(own[2]);
    for (const [re, tpl] of MSG_PAT) {
      const x = re.exec(m);
      if (x) return T(tpl).replace(/@(\d)/g, (_, i) => msgT(x[+i]));
    }
    return T(m);
  };
  // the same for a list: each line on its own
  // why a call failed, as text: an Error, Home Assistant's {code, message}, or its lost connection {error: {message}}
  const errText = (e) => { const x = e && e.error && typeof e.error === 'object' ? e.error : e; return String(x && (x.message || x.code) || (typeof x === 'object' ? 'unknown error' : x)); };
  const msgLinesT = (m) => String(m || '').split('\n').map((x) => x.startsWith('- ') ? '- ' + msgT(x.slice(2)) : msgT(x)).join('\n');
  // the last fit's message: its parts, split at '; ' outside brackets, each on its own
  const fitT = (m) => {
    const out = []; let depth = 0, from = 0;
    const x = String(m || '');
    for (let i = 0; i < x.length; i++) {
      if (x[i] === '(') depth++;
      else if (x[i] === ')') depth--;
      else if (x[i] === ';' && x[i + 1] === ' ' && depth <= 0) { out.push(x.slice(from, i)); from = i + 2; }
    }
    return out.concat(x.slice(from)).map(msgT).join('; ');
  };
  // sensor.wpo_health's state: ok / degraded / no plan
  const HEALTH_TXT = { ok: 'OK', degraded: 'Reduced', 'no plan': 'No plan' };
  const healthT = (v) => T(HEALTH_TXT[v] || v);
  // the local air shift (model.local_air, from panel_data): the forecast of the air at the outdoor unit = the
  // Open-Meteo forecast + this; null: not known or no *Outdoor air at the unit* sensor (Open-Meteo's forecast then)
  const AIR = { p: null };
  const airShift = (irr, wind) => { const a = AIR.p; if (!a) return 0; const w = wind == null ? a.wind_ref : wind; return a.offset + a.sun * (irr || 0) / 100 + a.wind * (w - a.wind_ref) / 10; };
  // the plan's water temperatures come as the heat pump reads them (sensor.py _plan_attrs: true + the sensors' offset,
  // plan_heat.water_offset_k); the measured water is drawn corrected, so the plan is drawn on that scale too (true)
  const PW = { off: 0 };
  const planWater = (v) => v == null ? null : v - PW.off;
  const LS = {
    get(k, d) { try { const v = localStorage.getItem('heishaopt.' + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem('heishaopt.' + k, JSON.stringify(v)); } catch (e) { /* private mode */ } },
  };
  // the Energy flows' moving dots: the system's choice (prefers-reduced-motion), unless this browser chose with the card's
  // *Animate* button ('heishaopt.ef_animate': true | false; nothing is stored until the button is clicked)
  const EF_ANIM = {
    get() { const v = LS.get('ef_animate', null); return v === true || v === false ? v : !(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); },
    set(v) { LS.set('ef_animate', !!v); },
  };
  // the Energy flows' weather (clouds, rain, snow, fog, frost): on unless this browser turned it off with the card's
  // *Weather* button ('heishaopt.ef_weather')
  const EF_WX = {
    get() { return LS.get('ef_weather', true) !== false; },
    set(v) { LS.set('ef_weather', !!v); },
  };
  // light / dark: Home Assistant's own (hass.themes.darkMode), unless this browser chose the other with the bar's button
  // ('heishaopt.theme': 'dark' | 'light'; none: follow Home Assistant; nothing is stored until the button is clicked)
  // The choice lives in memory for this page; localStorage only carries it over (blocked storage: the button still works)
  const THEME = {
    mem: undefined,
    get() {
      if (this.mem !== undefined) return this.mem;
      try { const v = localStorage.getItem('heishaopt.theme'); return v === 'dark' || v === 'light' ? v : null; } catch (e) { return null; }
    },
    set(v) { this.mem = v || null; try { if (v) localStorage.setItem('heishaopt.theme', v); else localStorage.removeItem('heishaopt.theme'); } catch (e) { /* private mode */ } },
  };
  // a graph's own floor: once drawn, its box never gets lower than the plot, so emptied or redrawn it never makes the
  // page shorter (Safari, without scroll anchoring, pulled the scroll position up with it: #35)
  const keepMin = (el, px) => { el.style.minHeight = px + 'px'; };
  // #35: the panel redraws its blocks every few seconds, mostly with the same content. Swapped in anyway, Safari (no
  // scroll anchoring) lost the scroll position; swap() puts new content in only when it differs from what is shown:
  // the markup as put in, and the live state of the controls and tooltips (a value typed or a box ticked counts)
  const ctlState = (nodes) => {
    let s = '';
    for (const n of nodes) {
      if (n.nodeType !== 1) continue;
      for (const e of [n, ...n.querySelectorAll('input,select,textarea,option,.tip')]) {
        if (e.classList.contains('tip')) s += '\u0002' + (typeof e._tip === 'string' ? e._tip : '');
        else if (e.matches('input,select,textarea,option')) s += '\u0002' + (e.checked ? 1 : 0) + (e.selected ? 1 : 0) + e.value;
      }
    }
    return s;
  };
  function swap(el, ...kids) {
    const nodes = kids.flat().filter((c) => c != null && c !== false).map((c) => c.nodeType ? c : document.createTextNode(String(c)));
    const cur = el.childNodes;
    if (nodes.length === cur.length && nodes.every((n, i) => n === cur[i])) return false;            // the same nodes
    const html = nodes.map((n) => n.nodeType === 1 ? n.outerHTML : n.textContent).join('\u0001');
    if (el._swapHtml === html && nodes.length === cur.length && ctlState(nodes) === ctlState(cur)) return false;
    el._swapHtml = html; el.replaceChildren(...nodes); return true;
  }
  function h(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') e.className = v;
      else if (k === 'style') e.style.cssText = v;
      else if (k === 'html') e.innerHTML = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (k in e && typeof v !== 'string') e[k] = v;
      else e.setAttribute(k, v === true ? '' : (k === 'title' || k === 'aria-label' || k === 'placeholder') ? T(v) : v);
    }
    for (const c of kids.flat()) if (c != null && c !== false) e.append(c.nodeType ? c : document.createTextNode(typeof c === 'string' ? T(c) : String(c)));
    return e;
  }
  const md = (s) => esc(T(s)).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/\*(.+?)\*/g, '<i>$1</i>')
    .replace(/\[(.+?)\]\((https?:[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/\[(.+?)\]\((\/config\/[^)]+)\)/g, '<a href="$2">$1</a>').replace(/\n/g, '<br>');

  let TZ;                                            // the server's time zone (hass.config.time_zone)
  let LOC = { time_format: null, language: null };   // the user's HA profile: hass.locale (time_format 12 / 24 / language / system)
  // ONE rule for every time shown (text, chips, every graph's axis and legend): HA's own time format setting; 'language'
  // (and no setting) follows the language's custom, 'system' the browser's
  function hour12() {
    const f = LOC.time_format;
    if (f === '12') return true;
    if (f === '24') return false;
    try { return !!new Intl.DateTimeFormat(f === 'system' ? undefined : (LOC.language || undefined), { hour: 'numeric' }).resolvedOptions().hour12; } catch (e) { return false; }
  }
  const fmts = {};
  function tf(t, kind) {
    const h12 = hour12(), k = kind + '|' + TZ + '|' + h12;
    if (!fmts[k]) {
      const o = { hm: { hour: '2-digit', minute: '2-digit', hour12: h12 }, dhm: { weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: h12 },
        day: { weekday: 'short', day: 'numeric', month: 'short' }, dm: { day: 'numeric', month: 'short' }, ymd: { year: 'numeric', month: '2-digit', day: '2-digit' },
        wd: { weekday: 'long' }, dmhm: { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', hour12: h12 }, mon: { month: 'short', year: 'numeric' } }[kind];
      try { fmts[k] = new Intl.DateTimeFormat(kind === 'ymd' ? 'en-US' : undefined, Object.assign({ timeZone: TZ || undefined }, o)); } catch (e) { fmts[k] = new Intl.DateTimeFormat(undefined, o); }
    }
    if (kind === 'ymd') { const o = {}; for (const x of fmts[k].formatToParts(new Date(t * 1000))) o[x.type] = x.value; return o.year + '-' + o.month + '-' + o.day; }
    return fmts[k].format(new Date(t * 1000));
  }
  // the all-in price per kWh now and how it is built (ha/panel.price_now_info), to check against the bill (issue #10)
  function priceNowText(b) {
    if (!b) return md('**All-in price now**: not known (no price for this hour yet).');
    const e = (v) => fx(v, 4) + CU(' €/kWh');
    if (b.incl) return md(T('**All-in price now: ') + e(b.all_in) + T('**: the price ') + b.base_from + T(', with tax and VAT already included (*Price already includes tax and VAT* on).'));
    return md(T('**All-in price now: ') + e(b.all_in) + T('** = (price') + ' ' + e(b.base) + ' ' + b.base_from + T(' + markup ') + e(b.markup) + T(' + energy tax ') + e(b.energy_tax)
      + T(') × (1 + VAT ') + fx(b.vat_pct, 1) + ' %) = ' + e(b.ex_vat) + T(' + VAT ') + e(b.vat) + T('. Compare it with the price per kWh on your bill: a wrong markup, tax or VAT shows here.'));
  }
  // the time axis of every graph (uPlot's own labels would be 12 h with am/pm): days from a day's step, else the time
  // (with the weekday where the day changes)
  function timeVals(u, splits, ax, space, incr) {
    return splits.map((t, i) => incr >= D - 1 ? tf(t, 'dm') : i > 0 && tf(t, 'ymd') !== tf(splits[i - 1], 'ymd') ? tf(t, 'dhm') : tf(t, 'hm'));
  }
  function ago(t) {
    const s = nowS() - t; if (s < 90) return 'just now';
    const ago = (k, n) => T(k).split('@n').join(String(n));      // the number's place differs per language (il y a 5 min)
    if (s < 5400) return ago('@n min ago', Math.round(s / 60)); if (s < 2 * D) return ago('@n h ago', Math.round(s / H)); return ago('@n days ago', Math.round(s / D));
  }

  // colour-blind safe (Okabe-Ito); measured data in grey, the plan in blue
  const PAL = { plan: '#0072B2', plan2: '#56B4E9', low: '#E69F00', cap: '#D55E00', plimit: '#CC79A7', wanted: '#009E73',
    hw: '#CC79A7', defrost: '#56B4E9', comfort: '#009E73', hard: '#E69F00', yellow: '#F0E442', other: ['#8c564b', '#bcbd22', '#7f7f7f'] };
  const VIRIDIS = ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725'];
  // the Model's compressor range (the fitted model's, sensor attribute hz_range) for the colour scales; J-like without it
  function hzRange(p) { const r = p.attr('model').hz_range; return Array.isArray(r) && r.length === 2 ? r : [15, 70]; }
  function ramp(v, lo, hi, cols = VIRIDIS) {
    if (v == null) return '#888';
    const x = clamp((v - lo) / ((hi - lo) || 1), 0, 1) * (cols.length - 1), i = Math.min(cols.length - 2, Math.floor(x)), f = x - i;
    const p = (c) => [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16));
    const a = p(cols[i]), b = p(cols[i + 1]);
    return 'rgb(' + a.map((q, j) => Math.round(q + (b[j] - q) * f)).join(',') + ')';
  }
  const alpha = (c, a) => { if (c.startsWith('rgb(')) return c.replace('rgb(', 'rgba(').replace(')', ',' + a + ')');
    const p = [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16)); return 'rgba(' + p.join(',') + ',' + a + ')'; };

  // units: what a value is shown in, and how readings in other units convert
  // an amount with the currency's sign on its own side: €1.29 (gap ' ': € 1.29) or 1.29 zł
  const money = (v, gap = '') => CUR.after ? fx(v, 2) + ' ' + CUR.sign : CUR.sign + gap + fx(v, 2);
  const UNIT_DEC = { 'kW': 2, '°C': 1, 'K': 2, 'Hz': 0, '€/kWh': 3, '€/h': 3, '€': 2, 'l/min': 1, '%': 0, 'W/m²': 0, 'km/h': 0, 'COP': 2, 'kWh': 1 };
  const fmtU = (v, u) => v == null ? '–' : fx(v, UNIT_DEC[u] ?? 2) + (u === 'COP' ? '' : ' ' + CU(u));
  const fmtAxis = (v, u, d) => u === '€/kWh' ? (d == null ? Math.round(v * 100) : fx(v * 100, Math.max(0, d - 2))) + ' ' + CUR.sub : u === '€/h' ? fx(v, Math.max(2, d || 0))
    : d != null ? fx(v, d) : (Math.abs(v) < 10 && v % 1 ? fx(v, 1) : fx(v, 0));
  // decimals the tick step needs (a 0.5 step on 20-23 °C: 20.5, not 21 twice; 0.25: 20.25), at most 3
  const tickDec = (vals) => {
    const s = vals.length > 1 ? Math.abs(vals[1] - vals[0]) : 1; if (!s || !Number.isFinite(s)) return 0;
    let d = 0; while (d < 3 && Math.abs(s * 10 ** d - Math.round(s * 10 ** d)) > 1e-6 * 10 ** d) d++; return d;
  };
  const axisVals = (vals, un) => { const d = tickDec(vals); return vals.map((v) => fmtAxis(v, un, d)); };   // a value axis's labels
  function convFactor(unit, q) {
    const u = (unit || '').trim();
    if (q === 'kW') return u === 'W' ? 0.001 : u === 'MW' ? 1000 : 1;
    if (q === '€/kWh') return /MWh/i.test(u) ? 0.001 : /^(ct|c|cent)/i.test(u) || /^(p|pence|gbx|gr|grosz\w*|öre|øre|ore)\//i.test(u) ? 0.01 : 1;
    if (q === 'km/h') return { 'm/s': 3.6, mph: 1.609344, kn: 1.852, 'ft/s': 1.09728 }[u] || 1;
    return 1;
  }
  const isEnergy = (u) => /^(W|k|M)?Wh$/.test((u || '').trim());
  const energyToKwh = (u) => ({ Wh: 0.001, kWh: 1, MWh: 1000 }[(u || '').trim()] || 1);

  // step functions [[t, v], ...] (each value holds until the next point, tEnd, or maxHold) onto a grid of buckets
  function resample(pts, grid, step, tEnd, maxHold = Infinity, agg = 'mean') {
    const n = grid.length, out = new Array(n).fill(null);
    if (!pts || !pts.length) return out;
    let j = 0;
    for (let i = 0; i < n; i++) {
      const a = grid[i], b = a + step;
      while (j + 1 < pts.length && pts[j + 1][0] <= a) j++;
      let k = j, acc = 0, w = 0, mx = null;
      while (k < pts.length && pts[k][0] < b) {
        const end = Math.min(k + 1 < pts.length ? pts[k + 1][0] : tEnd, pts[k][0] + maxHold, tEnd);
        const t0 = Math.max(a, pts[k][0]), t1 = Math.min(b, end), v = pts[k][1];
        if (t1 > t0 && v != null) { acc += v * (t1 - t0); w += t1 - t0; if (mx == null || v > mx) mx = v; }
        k++;
      }
      if (w > 0) out[i] = agg === 'max' ? mx : acc / w;
    }
    return out;
  }

  // ------------------------------------------------------------------ data: history and statistics, cached per range
  class DataStore {
    constructor(panel) { this.p = panel; this.h = new Map(); this.s = new Map(); this.noStats = new Set(); }
    get hass() { return this.p._hass; }
    _missing(map, key, a, b) {
      const c = map.get(key); if (!c) return [[a, b]];
      const need = []; if (a < c.lo - 1) need.push([a, c.lo]); if (b > c.hi + 1) need.push([c.hi, b]); return need;
    }
    _merge(map, key, a, b, rows) {
      const c = map.get(key);
      if (!c) { map.set(key, { lo: a, hi: b, pts: rows }); return; }
      const all = c.pts.concat(rows).sort((x, y) => x[0] - y[0]), pts = [];
      for (const r of all) if (!pts.length || r[0] > pts[pts.length - 1][0]) pts.push(r);
      c.pts = pts; c.lo = Math.min(c.lo, a); c.hi = Math.max(c.hi, b);
    }
    async history(eids, t0, t1, attrs = false) {
      t1 = Math.min(t1, nowS()); if (t1 <= t0) return;
      const groups = new Map();
      for (const eid of new Set(eids)) {
        if (!eid) continue;
        for (const [a, b] of this._missing(this.h, attrs ? eid + '#a' : eid, t0, t1)) {
          const k = a + '|' + b; if (!groups.has(k)) groups.set(k, { a, b, ids: [] }); groups.get(k).ids.push(eid);
        }
      }
      await Promise.all([...groups.values()].map(async (g) => {
        let r = {};
        try {
          r = await this.hass.callWS({ type: 'history/history_during_period', start_time: new Date(g.a * 1000).toISOString(),
            end_time: new Date(g.b * 1000).toISOString(), entity_ids: g.ids, minimal_response: !attrs, no_attributes: !attrs,
            significant_changes_only: false }) || {};
        } catch (e) { r = {}; }
        for (const eid of g.ids) {
          const rows = (r[eid] || []).map((x) => [x.lu != null ? x.lu : (x.lc != null ? x.lc : isoS(x.last_updated)), attrs ? (x.a || x.attributes || {}) : (x.s != null ? x.s : x.state)]).filter((x) => x[0] != null);
          this._merge(this.h, attrs ? eid + '#a' : eid, g.a, g.b, rows);
        }
      }));
    }
    async stats(eids, t0, t1, period = 'hour') {
      const groups = new Map();
      for (const eid of new Set(eids)) {
        if (!eid || this.noStats.has(eid)) continue;
        for (const [a, b] of this._missing(this.s, eid + '|' + period, t0, t1)) {
          const k = a + '|' + b; if (!groups.has(k)) groups.set(k, { a, b, ids: [] }); groups.get(k).ids.push(eid);
        }
      }
      await Promise.all([...groups.values()].map(async (g) => {
        let r = {};
        try {
          r = await this.hass.callWS({ type: 'recorder/statistics_during_period', start_time: new Date(g.a * 1000).toISOString(),
            end_time: new Date(g.b * 1000).toISOString(), statistic_ids: g.ids, period, types: ['mean', 'max', 'min', 'change', 'state'] }) || {};
        } catch (e) { r = {}; }
        for (const eid of g.ids) {
          const rows = (r[eid] || []).map((x) => [isoS(x.start), num(x.mean), num(x.max), num(x.min), num(x.change), num(x.state)]).filter((x) => x[0] != null);
          if (!rows.length && !this.s.has(eid + '|' + period)) this.noStats.add(eid);
          this._merge(this.s, eid + '|' + period, g.a, g.b, rows);
        }
      }));
    }
    async weather(t0, t1) {                           // the past hours of Open-Meteo (HeishaOpt's weather history)
      t1 = Math.min(t1, nowS()); if (t1 <= t0) return;
      for (const [a, b] of this._missing(this.h, '#wx', t0, t1)) {
        let r = null;
        try { r = await this.hass.callWS({ type: 'wp_optimizer/weather_past', start: a, end: b }); } catch (e) { r = null; }
        if (r) this._merge(this.h, '#wx', a, b, (r.rows || []).map((x) => [num(x[0]), x]).filter((x) => x[0] != null));
      }
    }
    wx(i) { return this.hist('#wx').map((p) => [p[0], num(p[1][i])]); }
    hist(eid, attrs = false) { const c = this.h.get(attrs ? eid + '#a' : eid); return c ? c.pts : []; }
    stat(eid, period = 'hour') { const c = this.s.get(eid + '|' + period); return c ? c.pts : []; }
    async tail() {                                     // new readings since the last fetch, for every cached entity
      const now = nowS(), ids = [];
      for (const [k, c] of this.h) if (!k.endsWith('#a') && now - c.hi < 2 * H) ids.push(k);
      if (ids.length) await this.history(ids, now - 60, now);
    }
  }

  // ------------------------------------------------------------------ the time series (measured, plan, settings)
  // kind: m measured (grey), p plan (blue), l limit or setting (dashed); src: hist (S: source, E: own entity),
  // plan (a plan row field), ahist (an attribute's history, then the plan), derived
  const rowDt = (rows) => rows.length > 1 ? isoS(rows[1].start) - isoS(rows[0].start) : 900;
  const SERIES = {};
  function S(id, o) { SERIES[id] = Object.assign({ id, width: 2, kind: 'm' }, o); }
  const notLow = (r) => r.q_set > 0 && r.mode !== 'low', isLow = (r) => r.q_set > 0 && r.mode === 'low';
  // heat & power
  // own corrected values only (the raw HeishaMon reading only as a fallback where no corrected one exists); the legend
  // names carry no (measured) / (plan) / (corrected): the now marker splits history and plan, colour and style the series
  // hot water on this heat pump: only when HeishaMon's DHW installed (TOP100) says Installed (panel_data hot_water;
  // owner, 21 Dec 2026, #39): not installed, unknown, disabled or missing hides it everywhere
  const HW = (p) => p.ws.hot_water === true;
  S('heat_m', { label: (p) => p.st(p.E('house_heat_power')) ? T('House heat') : T('Heat (raw HeishaMon, house + hot water)'), unit: 'kW', q: 'heat', area: 0.35, src: { hist: 'E:house_heat_power', alt: 'S:heat_power' } });
  S('heat_p', { label: 'House heat', unit: 'kW', q: 'heat', kind: 'p', area: 0.25, src: { plan: (r) => r.q_set } });
  S('heat_run_p', { label: 'Heating', unit: 'kW', q: 'heat', kind: 'p', area: 0.55, width: 0, src: { plan: (r) => notLow(r) ? r.q_set : 0 } });
  S('heat_low_p', { label: 'Minimum load', unit: 'kW', q: 'heat', kind: 'p', color: PAL.low, area: 0.55, width: 0, src: { plan: (r) => isLow(r) ? r.q_set : 0 } });
  // Other heat sources (observed, not steered): each source's heat (measured or learned; sensor.wpo_other_heat's
  // heat_1..3), the total, and the plan's assumption (the heat now fading out)
  const OTHER = (p) => p.attr('other_heat').sources || [];
  for (const i of [1, 2, 3]) S('other_' + i, { label: (p) => (p.attr('other_heat')['name_' + i] || T('Other heat source ') + i) + T(' (other heat source)'), unit: 'kW', q: 'heat', color: PAL.other[i - 1], area: 0.45, width: 1, when: (p) => OTHER(p).length >= i, src: { ahist: 'E:other_heat', a: 'heat_' + i } });
  S('other_m', { label: 'Other heat sources, total', unit: 'kW', q: 'heat', color: PAL.other[0], width: 1, hidden: true, when: (p) => OTHER(p).length > 0, src: { hist: 'E:other_heat' } });
  S('other_p', { label: 'Other heat sources (the heat now, fading out)', unit: 'kW', q: 'heat', kind: 'p', color: PAL.other[0], dash: [3, 3], area: 0.2, when: (p) => OTHER(p).length > 0, src: { plan: (r) => r.q_other || 0 } });
  S('heat_all_m', { label: 'Heat power (house + hot water)', unit: 'kW', q: 'heatall', src: { hist: 'E:heat_power' } });
  S('hw_m', { label: 'Hot water heat power', unit: 'kW', q: 'hw', color: PAL.hw, area: 0.3, when: HW, src: { hist: 'E:hot_water_heat_power' } });
  S('heat_max_p', { label: 'Max heat (weather and capacity)', unit: 'kW', q: 'heatlim', kind: 'l', dash: [6, 4], src: { plan: (r) => r.q_max_cond != null ? r.q_max_cond : r.q_max } });
  S('heat_cap_l', { label: 'Live cap (the lower limit in force)', unit: 'kW', q: 'heatlim', kind: 'l', color: PAL.cap, dash: [4, 3], src: { ahist: 'E:power_limit_hz', a: 'heat_kw' } });
  S('heat_plim_p', { label: 'Max heat under the plan power limit', unit: 'kW', q: 'heatlim', kind: 'l', color: PAL.plimit, dash: [6, 4], src: { plan: (r) => r.q_limit } });
  S('elec_m', { label: 'Electricity', unit: 'kW', q: 'elec', area: 0.7, dark: true, src: { hist: 'S:elec_power' } });
  S('elec_p', { label: 'Electricity', unit: 'kW', q: 'elec', kind: 'p', area: 0.3, src: { plan: (r) => r.p_el } });
  S('elec_run_p', { label: 'Electricity, heating', unit: 'kW', q: 'elec', kind: 'p', color: '#00507d', area: 0.9, width: 0, src: { plan: (r) => notLow(r) ? r.p_el : 0 } });
  S('elec_low_p', { label: 'Electricity, minimum load', unit: 'kW', q: 'elec', kind: 'p', color: '#a86f00', area: 0.9, width: 0, src: { plan: (r) => isLow(r) ? r.p_el : 0 } });
  S('elec_max_p', { label: 'Max electricity (weather and capacity)', unit: 'kW', q: 'plimit', kind: 'l', dash: [6, 4], src: { plan: (r) => r.p_el_max } });
  S('elec_plim_p', { label: 'Max electricity under the plan power limit', unit: 'kW', q: 'plimit', kind: 'l', color: PAL.plimit, dash: [6, 4], src: { plan: (r) => r.p_el_limit } });
  S('plimit_now', { label: 'Power limit now (setting)', unit: 'kW', q: 'plimit', kind: 'l', color: PAL.cap, dash: [4, 3], src: { hist: 'E:power_limit', zeroNull: true, extend: true } });
  S('plimit_plan', { label: 'Plan power limit (setting)', unit: 'kW', q: 'plimit', kind: 'l', color: PAL.plimit, dash: [2, 3], src: { hist: 'E:power_limit_plan', zeroNull: true, extend: true } });
  S('plimit_step', { label: 'Plan power limit per step (setting and schedules)', unit: 'kW', q: 'plimit', kind: 'l', color: PAL.plimit, width: 2, src: { plan: (r) => r.p_limit } });
  // in the main graph, only with a second heat source; behind the heat pump's heat, with its own line
  S('src_heat_p', { label: '{src}', unit: 'kW', q: 'heat', kind: 'p', color: PAL.cap, area: 0.45, when: (p) => (p.ws.settings || {}).hybrid === true, src: { plan: (r) => r.q_boiler || 0 } });
  S('bh_heat_p', { label: 'Backup heater', unit: 'kW', q: 'heat', kind: 'p', color: PAL.cap, area: 0.45, when: (p) => (p.ws.settings || {}).control_heater === true && (p.ws.settings || {}).hybrid !== true, src: { plan: (r) => r.q_heater || 0 } });
  S('hyb_hp_p', { label: 'Heat pump', unit: 'kW', q: 'hybrid', kind: 'p', area: 0.5, src: { plan: (r) => r.q_set || 0 } });
  S('hyb_b_p', { label: '{src}', unit: 'kW', q: 'hybrid', kind: 'p', color: PAL.cap, area: 0.5, src: { plan: (r) => r.q_boiler || 0 } });
  // the hot-water tank (ADR-0012), only with a tank (panel_data "tank"): the planned Tank runs (a band: their
  // electricity) and the planned tank temperature, with Plan hot water on
  const TANK = (p) => !!p.ws.tank;
  S('elec_tank_p', { label: 'Electricity, Tank run', unit: 'kW', q: 'elec', kind: 'p', color: PAL.hw, area: 0.9, width: 0, when: TANK, src: { plan: (r) => r.tank ? r.p_el : 0 } });
  S('tank_m', { label: 'Tank', unit: '°C', q: 'tank', when: TANK, src: { hist: 'S:tank_temp' } });
  S('tank_p', { label: 'Tank', unit: '°C', q: 'tank', kind: 'p', linear: true, when: TANK, src: { plan: (r) => r.tank_temp == null ? null : r.tank_temp, atEnd: true } });
  S('tank_end_p', { label: 'Planned run end', unit: '°C', q: 'tank', kind: 'p', dash: [4, 3], when: TANK, src: { plan: (r) => r.tank ? (r.tank_end == null ? null : r.tank_end) : null } });
  S('tank_run_p', { label: 'Tank run', unit: 'kW', q: 'tank', kind: 'p', color: PAL.hw, area: 0.45, width: 0, when: TANK, src: { plan: (r) => r.tank == null ? null : (r.tank ? r.tank_pel : 0) } });
  // temperatures
  S('room_m', { label: 'Room', unit: '°C', q: 'room', src: { hist: 'S:room' } });
  S('room_est', { label: 'Room (HeishaOpt estimate the plan starts from)', unit: '°C', q: 'roomest', color: PAL.plan2, width: 1.5, dash: [3, 3], hidden: true, src: { ahist: 'E:comfort_target', a: 'room_estimate' } });
  S('room_p', { label: 'Room', unit: '°C', q: 'room', kind: 'p', linear: true, src: { plan: (r) => r.t_room, atEnd: true } });
  S('ctarget', { label: 'Room target', unit: '°C', q: 'comfort', kind: 'l', color: PAL.comfort, width: 1.5, src: { ahist: 'E:comfort_target', a: 'target', plan: (r) => r.target, atEnd: true } });
  S('cband_h', { label: 'Aims to stay below', unit: '°C', q: 'comfort', kind: 'l', color: PAL.comfort, width: 0.5, src: { ahist: 'E:comfort_target', a: 'band_high', plan: (r) => r.band_high, atEnd: true } });
  S('cband_l', { label: 'Aims to stay above', unit: '°C', q: 'comfort', kind: 'l', color: PAL.comfort, width: 0.5, src: { ahist: 'E:comfort_target', a: 'band_low', plan: (r) => r.band_low, atEnd: true } });
  S('clow', { label: 'Lowest room temperature', unit: '°C', q: 'comfort', kind: 'l', color: PAL.hard, width: 1, src: { ahist: 'E:comfort_target', a: 'min', plan: (r) => r.tmin, atEnd: true } });
  // outdoor: the air at the outdoor unit (Open-Meteo + the learned local shift), never the heat pump's own reading (it
  // reads lower with the alternative sensor on). Open-Meteo is the only weather source (no station, no weather entity)
  S('out_m', { label: 'Outdoor air at the unit', unit: '°C', q: 'out', src: { hist: 'E:outdoor_air' } });
  S('out_p', { label: (p) => p.airOn() && AIR.p ? T('Outdoor air at the unit (forecast)') : T('Outdoor (forecast)'), unit: '°C', q: 'out', kind: 'p', linear: true, src: { plan: (r) => r.t_out == null ? null : r.t_out + airShift(r.irr, r.wind) } });
  S('out_st_p', { label: 'Outdoor (forecast, Open-Meteo)', unit: '°C', q: 'outraw', kind: 'p', color: PAL.plan2, width: 1, dash: [2, 3], hidden: true, linear: true, when: (p) => p.airOn() && !!AIR.p, src: { plan: (r) => r.t_out } });
  S('out_hp', { label: (p) => p.setting('use_alt', 'switch') === true ? 'Heat pump outdoor sensor (raw HeishaMon, lower with the alt. sensor on)' : 'Heat pump outdoor sensor (raw HeishaMon)', unit: '°C', q: 'outraw', color: '#b07a5a', width: 1, hidden: true, src: { hist: 'S:outdoor_hp' } });
  // water: the readings corrected for the sensors' offset (*Correct the water temperatures*); raw HeishaMon only without them
  S('flow_m', { label: (p) => p.waterLabel('Flow', true), unit: '°C', q: 'flow', src: { hist: 'E:corrected_flow_temperature', alt: 'S:outlet' } });
  S('ret_m', { label: (p) => p.waterLabel('Return', true), unit: '°C', q: 'ret', light: true, src: { hist: 'E:corrected_return_temperature', alt: 'S:inlet' } });
  S('flow_p', { label: 'Flow', unit: '°C', q: 'flow', kind: 'p', src: { plan: (r, i, rows) => planWater(r.flow != null ? r.flow : ((i > 0 && rows[i - 1].water != null ? rows[i - 1].water + r.water : 2 * r.water) / 2)) } });
  S('ret_p', { label: 'Return', unit: '°C', q: 'ret', kind: 'p', color: PAL.plan2, src: { plan: (r, i, rows) => planWater(r.ret != null ? r.ret : (r.flow != null ? null : ((i > 0 && rows[i - 1].water != null ? rows[i - 1].water + r.water : 2 * r.water) / 2))) } });
  S('tgt_hp', { label: 'Water target (heat pump, by its own raw reading)', unit: '°C', q: 'target', color: '#6250d6', width: 1.5, src: { hist: 'X:hp_target' } });
  S('tgt_sent', { label: 'Water target sent (HeishaOpt, for the raw reading)', unit: '°C', q: 'target', kind: 'l', color: PAL.wanted, dash: [4, 3], src: { hist: 'E:water_target' } });
  // the plan's water target is the one it would send: for the raw reading (+ water_offset_k), like the two above
  S('tgt_p', { label: 'Water target (for the raw reading)', unit: '°C', q: 'target', kind: 'p', dash: [2, 3], src: { plan: (r) => r.water_target } });
  // weather
  // the past hours: Open-Meteo's, as HeishaOpt stored them (no weather sensors of its own since 16 Dec 2026); wx: the
  // column of the weather_past rows [ts, wind, sun, humidity]
  S('sun_m', { label: 'Sun', unit: 'W/m²', q: 'sun', area: 0.15, src: { wx: 2 } });
  S('wind_m', { label: 'Wind', unit: 'km/h', q: 'wind', src: { wx: 1 } });
  S('rh_m', { label: 'Humidity', unit: '%', q: 'rh', src: { wx: 3 } });
  S('sun_p', { label: 'Sun (forecast)', unit: 'W/m²', q: 'sun', kind: 'p', area: 0.25, src: { plan: (r) => r.irr } });
  S('wind_p', { label: 'Wind (forecast)', unit: 'km/h', q: 'wind', kind: 'p', linear: true, src: { plan: (r) => r.wind } });
  S('rh_p', { label: 'Humidity (forecast)', unit: '%', q: 'rh', kind: 'p', linear: true, src: { plan: (r) => r.rh } });
  // compressor
  S('hz_m', { label: 'Compressor', unit: 'Hz', q: 'hz', src: { hist: 'S:compressor_freq' } });
  S('hz_p', { label: 'Compressor', unit: 'Hz', q: 'hz', kind: 'p', src: { plan: (r) => r.hz } });
  S('hz_low_p', { label: 'Minimum load', unit: 'Hz', q: 'hz', kind: 'p', color: PAL.low, area: 0.35, width: 0, src: { plan: (r) => r.mode === 'low' ? r.hz : null } });
  S('hz_want', { label: 'Wanted (frequency control)', unit: 'Hz', q: 'hzctl', kind: 'l', color: PAL.wanted, dash: [5, 3], src: { hist: 'E:freq_wanted' } });
  S('hz_est', { label: 'Estimate (frequency control)', unit: 'Hz', q: 'hzctl', kind: 'p', color: PAL.plan2, width: 1.5, src: { hist: 'E:freq_estimate' } });
  S('hz_cap', { label: 'Live cap (the lower limit in force)', unit: 'Hz', q: 'hzlim', kind: 'l', color: PAL.cap, dash: [4, 3], src: { hist: 'E:power_limit_hz' } });
  S('hz_max_p', { label: 'Max frequency (weather and capacity, with the alternative sensor when it gives more)', unit: 'Hz', q: 'hzlim', kind: 'l', dash: [6, 4], src: { plan: (r) => r.hz_max } });
  S('hz_max_off_p', { label: 'Max frequency without the alternative sensor', unit: 'Hz', q: 'hzlim', kind: 'l', dash: [2, 3], width: 1, src: { plan: (r) => r.hz_max_off } });
  S('hz_plim_p', { label: 'Max frequency under the plan power limit', unit: 'Hz', q: 'hzlim', kind: 'l', color: PAL.plimit, dash: [6, 4], src: { plan: (r) => r.hz_limit } });
  // price and cost
  S('price_m', { label: 'Price (all-in)', unit: '€/kWh', q: 'price', src: { hist: 'S:price', price: true } });
  S('price_p', { label: 'Price (all-in)', unit: '€/kWh', q: 'price', kind: 'p', src: { plan: (r) => r.price_est ? null : r.price } });
  S('price_fc', { label: 'Price (forecast)', unit: '€/kWh', q: 'price', kind: 'p', dash: [5, 4], src: { plan: (r, i, rows) => (r.price_est || (rows[i + 1] && rows[i + 1].price_est)) ? r.price : null } });
  S('cost_m', { label: 'Electricity cost', unit: '€/h', q: 'cost', src: { derived: (c) => c.get('elec_m').map((e, i) => { const p = c.get('price_m')[i]; return e == null || p == null ? null : e * p; }) } });
  S('cost_p', { label: 'Electricity cost', unit: '€/h', q: 'cost', kind: 'p', area: 0.25, src: { plan: (r, i, rows) => r.cost == null ? null : r.cost * H / rowDt(rows) } });
  S('cop_m', { label: 'COP', unit: 'COP', q: 'cop', src: { hist: 'E:cop_now' } });
  S('cop_p', { label: 'COP', unit: 'COP', q: 'cop', kind: 'p', src: { plan: (r) => r.cop } });
  // pump
  S('pump_m', { label: (p) => p.st(p.E('corrected_flow_rate')) ? T('Pump flow') : T('Pump flow (raw HeishaMon)'), unit: 'l/min', q: 'pump', src: { hist: 'E:corrected_flow_rate', alt: 'S:pump_flow' } });
  S('pump_p', { label: 'Pump flow', unit: 'l/min', q: 'pump', kind: 'p', src: { plan: (r) => r.pump_lpm } });

  // the series selector: quantities (measured and plan together) by kind
  // a graph's legend without the cursor on it: the values now (a time graph: the last point at or before now), else
  // the last point (the newest bar), so the values read without hovering (Tweakers 18 Dec 2026)
  function legendIdle(u) {
    if (!u || !u.cursor || (u.cursor.left != null && u.cursor.left >= 0 && u.cursor.idx != null)) return;   // the cursor is on it
    const xs = u.data && u.data[0]; if (!xs || !xs.length) return;
    let i = xs.length - 1;
    if (u.scales.x && u.scales.x.time) { const n = Date.now() / 1000; while (i > 0 && xs[i] > n) i--; }
    if (u.legend && u.legend.idx === i) return;
    u.setLegend({ idx: i }, false);
  }
  const QUANT = [
    ['Heat & power', [['heat', 'House heat', ['heat_m', 'heat_p']], ['hw', 'Hot water heat', ['hw_m']], ['heatall', 'Heat power (all)', ['heat_all_m']],
      ['elec', 'Electricity', ['elec_m', 'elec_p']], ['heatlim', 'Heat limits', ['heat_max_p', 'heat_cap_l', 'heat_plim_p']], ['other', 'Other heat sources', ['other_1', 'other_2', 'other_3', 'other_m', 'other_p']], ['plimit', 'Power limits', ['plimit_now', 'plimit_plan', 'plimit_step', 'elec_max_p', 'elec_plim_p']]]],
    ['Temperatures', [['room', 'Room', ['room_m', 'room_p']], ['roomest', 'Room (estimate)', ['room_est']], ['comfort', 'Room target', ['ctarget', 'cband_h', 'cband_l', 'clow']], ['out', 'Outdoor', ['out_m', 'out_p']],
      ['outraw', 'Outdoor (raw: Open-Meteo forecast, heat pump sensor)', ['out_st_p', 'out_hp']],
      ['flow', 'Flow', ['flow_m', 'flow_p']], ['ret', 'Return', ['ret_m', 'ret_p']], ['target', 'Water target', ['tgt_hp', 'tgt_sent', 'tgt_p']],
      ['tank', 'Hot-water tank', ['tank_m', 'tank_p']]]],
    ['Compressor', [['hz', 'Frequency', ['hz_m', 'hz_p']], ['hzctl', 'Frequency control', ['hz_want', 'hz_est']], ['hzlim', 'Frequency limits', ['hz_cap', 'hz_max_p', 'hz_max_off_p', 'hz_plim_p']], ['cop', 'COP', ['cop_m', 'cop_p']]]],
    ['Prices & cost', [['price', 'Price', ['price_m', 'price_p', 'price_fc']], ['cost', 'Cost per hour', ['cost_m', 'cost_p']]]],
    ['Pump', [['pump', 'Pump flow', ['pump_m', 'pump_p']]]],
    ['Weather', [['sun', 'Sun', ['sun_m', 'sun_p']], ['wind', 'Wind', ['wind_m', 'wind_p']], ['rh', 'Humidity', ['rh_m', 'rh_p']]]],
    ['Hybrid', [['hybrid', 'Heat pump and {src} (plan)', ['hyb_hp_p', 'hyb_b_p']]]],
  ];
  const QMAP = {}; for (const [, qs] of QUANT) for (const [id, label, ser] of qs) QMAP[id] = { id, label, ser, unit: SERIES[ser[0]].unit };
  const EXPLORE_PRESETS = { 'Overview': ['heat', 'elec', 'price'], 'Plan & price': ['heat', 'cost', 'price'], 'Water & room': ['room', 'flow', 'ret', 'target', 'out'], 'Compressor': ['hz', 'hzctl', 'hzlim', 'elec'] };

  // the curated time graphs
  const CHARTS = {
    overview: { title: 'Heat, electricity and price', h: 230, series: ['heat_m', 'src_heat_p', 'heat_run_p', 'heat_low_p', 'bh_heat_p', 'elec_m', 'elec_run_p', 'elec_low_p', 'elec_tank_p', 'price_m', 'price_p', 'price_fc'],
      marks: ['starts', 'events'], derived: 'cop_cost' },
    room: { title: 'Room temperature (°C)', h: 230, series: ['cband_h', 'ctarget', 'cband_l', 'clow', 'room_m', 'room_p', 'room_est'],
      bands: [['cband_h', 'cband_l', PAL.comfort, 0.16]] },
    outdoor: { title: 'Outdoor temperature (°C)', h: 170, series: ['out_m', 'out_p', 'out_st_p', 'out_hp'], shade: true },
    sun: { title: 'Sun (W/m²)', h: 130, series: ['sun_m', 'sun_p'] },
    wind: { title: 'Wind (km/h)', h: 130, series: ['wind_m', 'wind_p'] },
    rh: { title: 'Humidity (%)', h: 130, series: ['rh_m', 'rh_p'] },
    price: { title: 'Electricity price, all-in (€/kWh)', h: 190, series: ['price_m', 'price_p', 'price_fc'], shade: true, priceBands: true },
    cost: { title: 'Cost (€ per hour)', h: 160, series: ['cost_m', 'cost_p'] },
    heat: { title: 'Heat (kW)', h: 200, series: ['heat_m', 'hw_m', 'other_1', 'other_2', 'other_3', 'other_m', 'heat_p', 'heat_low_p', 'other_p', 'heat_max_p', 'heat_cap_l', 'heat_plim_p'], marks: ['starts', 'events'] },
    hybrid: { title: 'Heat pump and {src}, plan (kW)', h: 170, series: ['hyb_hp_p', 'hyb_b_p'] },
    tank: { title: 'Hot-water tank (°C) and planned Tank runs (kW)', h: 170, series: ['tank_m', 'tank_p', 'tank_end_p', 'tank_run_p'] },
    elec: { title: 'Electricity use (kW)', h: 190, series: ['elec_m', 'elec_p', 'plimit_now', 'plimit_plan', 'plimit_step', 'elec_max_p', 'elec_plim_p'] },
    cop: { title: 'COP (heat ÷ electricity)', h: 170, series: ['cop_m', 'cop_p'], shade: true },
    hz: { title: 'Compressor frequency (Hz)', h: 220, series: ['hz_low_p', 'hz_m', 'hz_p', 'hz_est', 'hz_want', 'hz_cap', 'hz_max_p', 'hz_max_off_p', 'hz_plim_p'], marks: ['moves'] },
    water: { title: 'Water temperatures (°C)', h: 210, series: ['flow_m', 'ret_m', 'flow_p', 'ret_p', 'tgt_hp', 'tgt_sent'], shade: true, marks: ['events'] },
    pump: { title: 'Pump flow (l/min)', h: 160, series: ['pump_m', 'pump_p'], shade: true },
  };

  const VIEW_PRESETS = [['4 h', -2 * H, 2 * H], ['24 h', -6 * H, 18 * H], ['48 h plan', -6 * H, null]];                       // longer: zoom out (wheel, pinch) or Explore
  function bucketFor(span) { return span <= 5 * H ? 60 : span <= 36 * H ? 300 : span <= 10 * D ? 900 : 3600; }

  // the first plain wheel over a graph (it scrolls the page) shows once, per browser, how to zoom
  const WHEEL_HINT = { shown: false };
  function wheelHint(over) {
    WHEEL_HINT.shown = true; LS.set('wheelHint', true);
    const mac = /Mac|iPhone|iPad/.test(navigator.platform || ''), el = h('div', { class: 'wheelhint', role: 'status' }, (mac ? '⌘' : T('Ctrl')) + T(' + scroll or pinch to zoom · drag to select a period · double-click resets'));
    over.parentNode.appendChild(el);
    setTimeout(() => el.classList.add('out'), 3500); setTimeout(() => el.remove(), 4200);
  }

  // ------------------------------------------------------------------ uPlot chart wrappers
  class TimeChart {
    constructor(panel, id, spec) { this.p = panel; this.id = id; this.spec = spec; this.u = null; this.el = h('div', { class: 'chart' }); this.info = h('div', { class: 'derived' }); }
    defs() { return this.spec.series.map((s) => SERIES[s]).filter((d) => d && this.p.seriesAvailable(d)); }
    build(ctx) {
      const defs = this.defs(), key = defs.map((d) => d.id + '=' + L(d.label, this.p)).join(',') + '|' + SRC.name;
      const data = [ctx.grid].concat(defs.map((d) => ctx.get(d.id)));
      this.ctx = ctx;
      if (!this.u || this.key !== key || this.themeKey !== this.p.themeKey) { this.create(defs, data); this.key = key; this.themeKey = this.p.themeKey; }
      else { this.u.setData(data, false); if (this.el.clientWidth && Math.abs(this.u.width - this.el.clientWidth) > 2) this.resize(); }
      this.p.syncing = true; this.u.setScale('x', { min: this.p.view.x0, max: this.p.view.x1 }); this.p.syncing = false;
    }
    create(defs, data) {
      const uPlot = window.uPlot, p = this.p, th = p.theme;
      if (this.u) { this.u.destroy(); this.u = null; }
      const units = [...new Set(defs.map((d) => d.unit))].slice(0, 2);
      const series = [{ value: (u, v) => v == null ? '–' : tf(v, 'dhm') }].concat(defs.map((d) => {
        const col = d.color || (d.kind === 'p' ? PAL.plan : d.kind === 'l' && !d.color ? th.meas : d.dark ? th.measDark : d.light ? th.measLight : th.meas);
        const o = { label: L(d.label, p), show: !(d.hidden && this.id !== 'explore'), scale: units.includes(d.unit) ? d.unit : units[0], stroke: col, width: d.width, spanGaps: false,
          value: (u, v) => fmtU(v, d.unit), points: { show: false } };
        if (d.dash) o.dash = d.dash;
        if (d.area) o.fill = alpha(col, d.area);
        if (!d.linear) o.paths = uPlot.paths.stepped({ align: 1 });
        if (d.width === 0) o.width = 0;
        return o;
      }));
      const bands = (this.spec.bands || []).map(([a, b, c, al]) => {
        const i = defs.findIndex((d) => d.id === a), j = defs.findIndex((d) => d.id === b);
        return i >= 0 && j >= 0 ? { series: [i + 1, j + 1], fill: alpha(c, al) } : null;
      }).filter(Boolean);
      const axes = [{ stroke: th.text, grid: { stroke: th.grid, width: 1 }, ticks: { stroke: th.grid, width: 1, size: 4 }, size: 34, font: '11px ' + th.font, values: timeVals }]
        .concat(units.map((un, i) => ({ scale: un, side: i ? 1 : 3, stroke: th.text, size: 46, font: '11px ' + th.font, grid: { show: i === 0, stroke: th.grid, width: 1 },
          ticks: { show: false }, values: (u, vals) => axisVals(vals, un), label: units.length > 1 ? CU(un) : undefined, labelSize: 14, labelFont: '11px ' + th.font })));
      const scales = { x: { time: true } };
      for (const un of units) scales[un] = { range: (u, mn, mx) => rangeFor(un, mn, mx) };
      const self = this;
      const opts = {
        width: Math.max(280, this.el.clientWidth || 600), height: this.height(), series, axes, scales, bands,
        tzDate: (ts) => TZ ? uPlot.tzDate(new Date(ts * 1e3), TZ) : new Date(ts * 1e3),
        legend: { live: true }, padding: [8, 4, 0, 4],
        cursor: { sync: { key: 'wpo-time', setSeries: false }, drag: { x: true, y: false, setScale: false }, points: { size: 6 },
          bind: { dblclick: () => () => { p.view.reset(); return null; } } },
        hooks: {
          setSelect: [(u) => { if (u.select.width > 8) { const a = u.posToVal(u.select.left, 'x'), b = u.posToVal(u.select.left + u.select.width, 'x'); p.view.set(a, b); }
            u.setSelect({ left: 0, top: 0, width: 0, height: 0 }, false); }],
          setScale: [(u, k) => { if (k === 'x' && !p.syncing) p.view.set(u.scales.x.min, u.scales.x.max, self); }],
          drawClear: [(u) => self.drawUnder(u)],
          draw: [(u) => self.drawOver(u)],
          setCursor: [(u) => { legendIdle(u); self.showDerived(u); const t = u.cursor.idx == null || u.cursor.left == null || u.cursor.left < 0 ? null : u.posToVal(u.cursor.left, 'x');
            p.hoverTime(t); self.curTime(u, t); }],
          ready: [(u) => { self.bindGestures(u); legendIdle(u); }],
          setData: [(u) => legendIdle(u)],
        },
      };
      this.el.innerHTML = '';
      this.u = new uPlot(opts, data, this.el); this.u.root.classList.add('notime'); keepMin(this.el, opts.height);
      this.el.append(this.info);
    }
    // the time under the cursor, at the cursor's line along the bottom of the graph (every synced graph shows it)
    curTime(u, t) {
      let el = u.over.querySelector('.curtime');
      if (!el) { el = h('div', { class: 'curtime' }); u.over.append(el); }
      if (t == null || !isFinite(t)) { el.classList.add('hide'); return; }
      el.textContent = tf(t, 'dhm'); el.classList.remove('hide');
      const w = el.offsetWidth, W = u.over.clientWidth;
      el.style.left = Math.max(0, Math.min(W - w, u.cursor.left - w / 2)) + 'px';
    }
    height() { return Math.round(this.spec.h * (this.p.narrowScreen ? 0.85 : 1)); }
    resize() { if (this.u && this.el.clientWidth) { this.u.setSize({ width: this.el.clientWidth, height: this.height() }); keepMin(this.el, this.height()); } }
    destroy() { if (this.u) this.u.destroy(); this.u = null; }
    // shading under the series: when it ran (grey), when the plan runs it (blue), minimum load (orange), cheap / dear hours
    drawUnder(u) {
      const c = this.ctx; if (!c) return;
      const g = c.grid, st = c.step, ctx = u.ctx, { left, top, width, height } = u.bbox;
      ctx.save(); ctx.beginPath(); ctx.rect(left, top, width, height); ctx.clip();
      const span = (i, col) => { const a = u.valToPos(g[i], 'x', true), b = u.valToPos(g[i] + st, 'x', true); ctx.fillStyle = col; ctx.fillRect(a, top, Math.max(1, b - a), height); };
      if (this.spec.priceBands && c.priceBand) for (let i = 0; i < g.length; i++) { const b = c.priceBand[i]; if (b) span(i, b < 0 ? 'rgba(0,158,115,0.10)' : 'rgba(213,94,0,0.08)'); }
      if (this.spec.shade) {
        for (let i = 0; i < g.length; i++) {
          if (c.runM[i]) span(i, this.p.theme.shadeMeas);
          if (c.runP[i]) span(i, 'rgba(0,114,178,0.10)');
          if (c.lowP[i]) span(i, 'rgba(230,159,0,0.14)');
        }
      }
      ctx.restore();
    }
    drawOver(u) {
      const c = this.ctx; if (!c) return;
      const ctx = u.ctx, { left, top, width, height } = u.bbox, th = this.p.theme, dpr = devicePixelRatio || 1;
      ctx.save(); ctx.beginPath(); ctx.rect(left, top, width, height); ctx.clip();
      const marks = this.spec.marks || [];
      if (marks.includes('events')) {                // hot water (pink) and defrost (light blue) as a strip along the bottom
        const g = c.grid, st = c.step, y = top + height - 5 * dpr;
        for (let i = 0; i < g.length; i++) {
          const a = u.valToPos(g[i], 'x', true), b = u.valToPos(g[i] + st, 'x', true);
          if (c.hw[i]) { ctx.fillStyle = PAL.hw; ctx.fillRect(a, y, Math.max(1, b - a), 5 * dpr); }
          if (c.defrost[i]) { ctx.fillStyle = PAL.defrost; ctx.fillRect(a, y - 5 * dpr, Math.max(1, b - a), 5 * dpr); }
        }
      }
      if (marks.includes('starts')) {                // planned starts: a small triangle at the top
        ctx.fillStyle = PAL.plan;
        for (const t of c.starts) { const x = u.valToPos(t, 'x', true); ctx.beginPath(); ctx.moveTo(x - 4 * dpr, top); ctx.lineTo(x + 4 * dpr, top); ctx.lineTo(x, top + 7 * dpr); ctx.fill(); }
      }
      if (marks.includes('moves') && c.moves.length && u.scales.Hz) {   // the last frequency moves: from → to
        ctx.lineWidth = 2 * dpr;
        for (const m of c.moves) {
          ctx.strokeStyle = m.dir === 'up' ? PAL.low : PAL.plan;
          ctx.beginPath(); ctx.moveTo(u.valToPos(m.t0, 'x', true), u.valToPos(m.from, 'Hz', true)); ctx.lineTo(u.valToPos(m.t1, 'x', true), u.valToPos(m.to, 'Hz', true)); ctx.stroke();
          ctx.fillStyle = PAL.wanted; const xw = u.valToPos(m.t1, 'x', true), yw = u.valToPos(m.wanted, 'Hz', true); ctx.fillRect(xw - 3 * dpr, yw - 1 * dpr, 6 * dpr, 2 * dpr);
        }
      }
      const tn = nowS(), xn = u.valToPos(tn, 'x', true);   // now
      if (xn >= left && xn <= left + width) {
        ctx.strokeStyle = th.text; ctx.lineWidth = 1 * dpr; ctx.setLineDash([3 * dpr, 3 * dpr]);
        ctx.beginPath(); ctx.moveTo(xn, top); ctx.lineTo(xn, top + height); ctx.stroke(); ctx.setLineDash([]);
        ctx.fillStyle = th.text; ctx.font = (10 * dpr) + 'px ' + th.font; ctx.fillText(T('now'), xn + 3 * dpr, top + 10 * dpr);
      }
      ctx.restore();
    }
    showDerived(u) {
      const i = u.cursor.idx, c = this.ctx; if (i == null || !c) { this.info.textContent = ''; return; }
      const bits = [];
      if (this.spec.derived === 'cop_cost') {
        const q = c.get('heat_m')[i], e = c.get('elec_m')[i], pr = c.get('price_m')[i];
        if (q > 0.05 && e > 0.05) bits.push('COP ' + fx(q / e, 1));
        if (e != null && pr != null) bits.push('cost ' + fx(e * pr, 3) + CU(' €/h'));
        const row = c.planAt(c.grid[i]);
        if (row) { if (row.cop) bits.push(T('plan COP ') + fx(row.cop, 1)); if (row.hz) bits.push('plan ' + fx(row.hz, 0) + ' Hz'); if (row.hz_max) bits.push('max ' + fx(row.hz_max, 0) + ' Hz');
          bits.push('plan: ' + (row.mode === 'low' ? T('minimum load') : row.q_set > 0 ? 'heating' : 'off') + (row.price_est ? T(', price forecast') : '')); }
      }
      this.info.textContent = bits.join(' · ');
    }
    bindGestures(u) {
      const p = this.p, over = u.over;
      over.addEventListener('wheel', (e) => {                // Ctrl/⌘ + wheel (or a trackpad pinch) zooms; a sideways swipe pans
        const x = u.posToVal(e.offsetX, 'x'), { x0, x1 } = p.view;
        if (e.ctrlKey || e.metaKey) { e.preventDefault(); const f = e.deltaY > 0 ? 1.25 : 0.8; p.view.set(x - (x - x0) * f, x + (x1 - x) * f); }
        else if (Math.abs(e.deltaX) > Math.abs(e.deltaY) * 1.5) { e.preventDefault(); const dx = (x1 - x0) * e.deltaX / over.clientWidth; p.view.set(x0 + dx, x1 + dx); }
        else if (e.deltaY && !WHEEL_HINT.shown && !LS.get('wheelHint', false)) wheelHint(over);   // plain wheel scrolls the page: say how to zoom, once
      }, { passive: false });
      let pinch = null;
      over.addEventListener('touchstart', (e) => {
        if (e.touches.length === 2) { const [a, b] = e.touches; pinch = { d: Math.abs(a.clientX - b.clientX) || 1, m: (a.clientX + b.clientX) / 2, x0: p.view.x0, x1: p.view.x1 }; }
        else if (e.touches.length === 1) { const r = over.getBoundingClientRect(); u.setCursor({ left: e.touches[0].clientX - r.left, top: e.touches[0].clientY - r.top }); }
      }, { passive: true });
      over.addEventListener('touchmove', (e) => {
        if (e.touches.length === 2 && pinch) {
          e.preventDefault();
          const [a, b] = e.touches, r = over.getBoundingClientRect(), d = Math.abs(a.clientX - b.clientX) || 1, f = pinch.d / d;
          const xm = pinch.x0 + (pinch.x1 - pinch.x0) * (pinch.m - r.left) / r.width, shift = ((a.clientX + b.clientX) / 2 - pinch.m) / r.width * (pinch.x1 - pinch.x0);
          p.view.set(xm - (xm - pinch.x0) * f - shift, xm + (pinch.x1 - xm) * f - shift);
        } else if (e.touches.length === 1) { const r = over.getBoundingClientRect(); u.setCursor({ left: e.touches[0].clientX - r.left, top: e.touches[0].clientY - r.top }); }
      }, { passive: false });
      over.addEventListener('touchend', () => { pinch = null; });
    }
  }
  function rangeFor(un, mn, mx) {
    if (mn == null || mx == null || !Number.isFinite(mn)) return [0, 1];
    const zero = ['kW', 'Hz', 'l/min', 'W/m²', 'km/h', 'COP', '€/h'].includes(un);
    let lo = zero ? Math.min(0, mn) : mn, hi = mx;
    if (un === '%') { hi = 100; lo = Math.min(lo, 60); }
    if (un === '°C') { lo = Math.floor(lo * 2) / 2 - 0.5; hi = Math.ceil(hi * 2) / 2 + 0.5; }
    if (un === '€/kWh') { lo = Math.min(0, lo); }
    if (hi - lo < 1e-6) hi = lo + 1;
    const pad = zero || un === '€/kWh' ? (hi - lo) * 0.08 : 0;
    return [lo < 0 ? lo - pad : lo, hi + pad];
  }

  // x–y graphs (outdoor temperature, ΔT, …) and bar graphs: one uPlot each, own x axis
  class XYChart {
    constructor(panel, spec) { this.p = panel; this.spec = spec; this.el = h('div', { class: 'chart' }); this.u = null; }
    async build() {
      const r = await this.spec.data(this.p);
      if (!r) { this.destroy(); this.el.innerHTML = '<div class="empty">' + esc(L(this.spec.empty || T('No data yet.'))) + '</div>'; return; }
      const uPlot = window.uPlot, th = this.p.theme, self = this;
      this.r = r; this.destroy(); this.el.innerHTML = '';
      const units = r.units || [...new Set(r.series.map((s) => s.unit))];
      const series = [{ label: L(r.xLabel), value: (u, v) => v == null ? '–' : (r.xFmt ? r.xFmt(v) : fx(v, 1)) }].concat(r.series.map((s) => {
        const col = s.color || th.meas, o = { label: L(s.label), scale: s.unit, stroke: col, width: s.width == null ? 2 : s.width, spanGaps: !!s.spanGaps, value: (u, v, si, i) => v == null ? '–' : (s.fmt ? s.fmt(v, i) : fmtU(v, s.unit)) };
        if (s.dash) o.dash = s.dash;
        if (s.area) o.fill = alpha(col, s.area);
        if (s.points) { o.paths = () => null; o.points = { show: false }; o.width = 0; }
        else { o.points = { show: false }; if (s.step) o.paths = uPlot.paths.stepped({ align: 1 }); if (s.bars) o.paths = uPlot.paths.bars({ size: [s.bars, Infinity], align: 0 }); }
        return o;
      }));
      const axes = [{ stroke: th.text, grid: { stroke: th.grid, width: 1 }, ticks: { show: false }, font: '11px ' + th.font, size: 36, label: L(r.xAxis), labelSize: 16, labelFont: '11px ' + th.font,
        values: r.xValues || (r.time ? timeVals : undefined) }]
        .concat(units.map((un, i) => ({ scale: un, side: i ? 1 : 3, stroke: th.text, size: 46, font: '11px ' + th.font, grid: { show: i === 0, stroke: th.grid, width: 1 }, ticks: { show: false },
          label: (r.axisLabels || {})[un] || CU(un), labelSize: 14, labelFont: '11px ' + th.font, values: (r.axisValues || {})[un] || ((u, vals) => axisVals(vals, un)) })));
      const scales = Object.assign({ x: { time: !!r.time, range: r.xRange ? () => r.xRange : undefined } }, r.scales || {});
      const opts = { width: Math.max(280, this.el.clientWidth || 600), height: this.spec.h || 220, series, axes, scales, padding: [8, 4, 0, 4],
        bands: (r.bands || []).map(([a, b, c, al]) => ({ series: [a + 1, b + 1], fill: alpha(c, al) })),
        tzDate: r.time ? (ts) => TZ ? uPlot.tzDate(new Date(ts * 1e3), TZ) : new Date(ts * 1e3) : undefined,
        legend: { live: true }, cursor: { points: { size: 6 }, drag: { x: !!r.time, y: false } },
        hooks: { drawClear: [(u) => r.under && r.under(u, th)], draw: [(u) => self.drawPoints(u)], setCursor: [legendIdle], ready: [legendIdle], setData: [legendIdle] } };
      this.u = new uPlot(opts, [r.x].concat(r.series.map((s) => s.values)), this.el); if (r.time) this.u.root.classList.add('notime'); keepMin(this.el, opts.height);
      if (r.note) this.el.append(h('div', { class: 'derived', html: md(r.note) }));
    }
    drawPoints(u) {                                  // point series: each point its own colour (e.g. by Hz)
      const ctx = u.ctx, dpr = devicePixelRatio || 1, { left, top, width, height } = u.bbox;
      ctx.save(); ctx.beginPath(); ctx.rect(left, top, width, height); ctx.clip();
      this.r.series.forEach((s, k) => {
        if (!s.points || !u.series[k + 1].show) return;
        const xs = u.data[0], ys = u.data[k + 1], rad = (s.size || 3) * dpr;
        for (let i = 0; i < xs.length; i++) {
          if (ys[i] == null) continue;
          ctx.fillStyle = s.colors ? s.colors[i] || s.color : s.color; ctx.globalAlpha = s.opacity || 0.75;
          ctx.beginPath(); ctx.arc(u.valToPos(xs[i], 'x', true), u.valToPos(ys[i], s.unit, true), rad, 0, 2 * Math.PI); ctx.fill();
        }
      });
      ctx.restore();
      if (this.r.over) this.r.over(u, this.p.theme);
    }
    resize() { if (this.u && this.el.clientWidth) this.u.setSize({ width: this.el.clientWidth, height: this.spec.h || 220 }); }
    destroy() { if (this.u) this.u.destroy(); this.u = null; }
  }
  // merge x–y point sets into one sorted x array (uPlot needs one x per graph)
  function xyMerge(sets) {
    const xs = [...new Set(sets.flatMap((s) => s.map((p) => Math.round(p[0] * 100) / 100)))].sort((a, b) => a - b), idx = new Map(xs.map((x, i) => [x, i]));
    return { x: xs, ys: sets.map((s) => { const y = new Array(xs.length).fill(null); for (const p of s) y[idx.get(Math.round(p[0] * 100) / 100)] = p[1]; return y; }),
      cs: sets.map((s) => { const c = new Array(xs.length).fill(null); for (const p of s) if (p[2] != null) c[idx.get(Math.round(p[0] * 100) / 100)] = p[2]; return c; }) };
  }

  // ------------------------------------------------------------------ the shared time view (zoom)
  class View {
    constructor(panel) { this.p = panel; const s = LS.get('view', null); this.preset = s ? s.preset : T('48 h plan'); this.rel = s && s.rel; this.apply(); }
    planEnd() { const a = this.p.attr('plan_heat'); return isoS(a.horizon_end) || (nowS() + 48 * H); }
    apply() {
      const n = nowS(), pr = VIEW_PRESETS.find((x) => x[0] === this.preset);
      if (pr) { this.x0 = n + pr[1]; this.x1 = pr[2] == null ? this.planEnd() : n + pr[2]; }
      else if (this.rel) { this.x0 = n + this.rel[0]; this.x1 = n + this.rel[1]; }
      else { this.preset = '48 h plan'; return this.apply(); }
    }
    setPreset(name) { this.preset = name; this.rel = null; this.apply(); this.changed(null); }
    reset() { this.setPreset('48 h plan'); }
    set(a, b, src) {
      if (!(b > a)) return;
      const span = clamp(b - a, 20 * 60, 400 * D), m = (a + b) / 2;
      this.x0 = m - span / 2; this.x1 = m + span / 2; this.preset = null; this.rel = [this.x0 - nowS(), this.x1 - nowS()];
      this.changed(src);
    }
    changed(src) {
      LS.set('view', { preset: this.preset, rel: this.rel });
      this.p.onView(src);
    }
  }

  // ------------------------------------------------------------------ the panel
  const STYLE = `
    /* uPlot 1.6.31 (MIT, vendor/uPlot.LICENSE) */ .uplot, .uplot *, .uplot *::before, .uplot *::after {box-sizing: border-box;}.uplot {line-height: 1.5;width: min-content;}.u-title {text-align: center;font-size: 18px;font-weight: bold;}.u-wrap {position: relative;user-select: none;}.u-over, .u-under {position: absolute;}.u-under {overflow: hidden;}.uplot canvas {display: block;position: relative;width: 100%;height: 100%;}.u-axis {position: absolute;}.u-legend {font-size: 14px;margin: auto;text-align: center;}.u-inline {display: block;}.u-inline * {display: inline-block;}.u-inline tr {margin-right: 16px;}.u-legend th {font-weight: 600;}.u-legend th > * {vertical-align: middle;display: inline-block;}.u-legend .u-marker {width: 1em;height: 1em;margin-right: 4px;background-clip: padding-box !important;}.u-inline.u-live th::after {content: ":";vertical-align: middle;}.u-inline:not(.u-live) .u-value {display: none;}.u-series > * {padding: 4px;}.u-series th {cursor: pointer;}.u-legend .u-off > * {opacity: 0.3;}.u-select {background: rgba(0,0,0,0.07);position: absolute;pointer-events: none;}.u-cursor-x, .u-cursor-y {position: absolute;left: 0;top: 0;pointer-events: none;will-change: transform;}.u-hz .u-cursor-x, .u-vt .u-cursor-y {height: 100%;border-right: 1px dashed #607D8B;}.u-hz .u-cursor-y, .u-vt .u-cursor-x {width: 100%;border-bottom: 1px dashed #607D8B;}.u-cursor-pt {position: absolute;top: 0;left: 0;border-radius: 50%;border: 0 solid;pointer-events: none;will-change: transform;/*this has to be !important since we set inline "background" shorthand */background-clip: padding-box !important;}.u-axis.u-off, .u-select.u-off, .u-cursor-x.u-off, .u-cursor-y.u-off, .u-cursor-pt.u-off {display: none;}
    :host { display: block; min-height: 100%; background: var(--primary-background-color); color: var(--primary-text-color);
      font-family: var(--paper-font-body1_-_font-family, var(--ha-font-family-body, Roboto, sans-serif)); --gap: 12px; }
    /* the other scheme than Home Assistant's (the bar's light / dark button): HA's default colours for it */
    :host(.force-light) { color-scheme: light; --primary-background-color: #fafafa; --secondary-background-color: #e5e5e5; --card-background-color: #fff;
      --primary-text-color: #212121; --secondary-text-color: #727272; --text-primary-color: #fff; --divider-color: rgba(0,0,0,.12);
      --app-header-background-color: #fff; --app-header-text-color: #212121; --state-icon-color: #44739e; --ha-card-box-shadow: none; }
    :host(.force-dark) { color-scheme: dark; --primary-background-color: #111111; --secondary-background-color: #282828; --card-background-color: #1c1c1c;
      --primary-text-color: #e1e1e1; --secondary-text-color: #9b9b9b; --text-primary-color: #fff; --divider-color: rgba(225,225,225,.12);
      --app-header-background-color: #1c1c1c; --app-header-text-color: #e1e1e1; --state-icon-color: #44739e; --ha-card-box-shadow: none; }
    .top { position: sticky; top: 0; z-index: 4; background: var(--app-header-background-color, var(--primary-background-color));
      color: var(--app-header-text-color, var(--primary-text-color)); border-bottom: 1px solid var(--divider-color); }
    .bar { display: flex; align-items: center; gap: 8px; min-height: 56px; padding: 4px 12px; flex-wrap: wrap; }
    .bar .title { font-size: 20px; flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; display: flex; align-items: flex-end; gap: 6px; }
    .bar .title .ver { font-size: 11px; line-height: 1; padding-bottom: 3px; opacity: .65; overflow: hidden; text-overflow: ellipsis; }   /* the version next to the logo (Tweakers, 21 Dec 2026) */
    .themebtn { display: inline-flex; align-items: center; justify-content: center; width: 32px; height: 32px; padding: 0; border: 0; border-radius: 50%;
      background: none; color: inherit; cursor: pointer; } .themebtn:hover { background: var(--secondary-background-color, rgba(127,127,127,.15)); }
    .themebtn:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; } .themebtn ha-icon { --mdc-icon-size: 20px; }
    .bar .title .logo { display: block; height: 30px; aspect-ratio: 510 / 139; background-color: currentColor; -webkit-mask: var(--logo) no-repeat left center / contain; mask: var(--logo) no-repeat left center / contain; }
    .hstatus { padding: 2px 12px 8px; } .hstatus:empty { display: none; }
    .tabs { display: flex; gap: 2px; overflow-x: auto; padding: 0 8px; scrollbar-width: none; }
    .tab { padding: 10px 14px; cursor: pointer; border: 0; background: none; color: inherit; font: inherit; font-size: 14px; opacity: .75; border-bottom: 2px solid transparent; white-space: nowrap; }
    .tab.on { opacity: 1; border-bottom-color: var(--primary-color); color: var(--primary-color); }
    .zoom { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 6px 12px; border-top: 1px solid var(--divider-color); font-size: 13px; }
    .zoom button, .chipbtn { border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); border-radius: 14px; padding: 3px 10px; font: inherit; font-size: 12px; cursor: pointer; }
    .zoom button.on, .chipbtn.on { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
    .chipbtn[disabled] { opacity: .4; cursor: not-allowed; }
    .zoom .range { color: var(--secondary-text-color); }
    .zoom .hover { margin-left: auto; font-weight: 500; font-variant-numeric: tabular-nums; } .zoom .hover:not(:empty)::after { content: " ·"; font-weight: 400; color: var(--secondary-text-color); }
    .wrap { max-width: 1400px; margin: 0 auto; padding: var(--gap); display: flex; flex-direction: column; gap: var(--gap); container-type: inline-size; }
    .card { background: var(--card-background-color, #fff); border-radius: var(--ha-card-border-radius, 12px); border: 1px solid var(--divider-color);
      box-shadow: var(--ha-card-box-shadow, none); padding: 12px 14px; min-width: 0; }
    .card h2 { margin: 0 0 6px; font-size: 16px; font-weight: 500; display: flex; align-items: center; gap: 8px; }
    .card h3 { margin: 10px 0 4px; font-size: 14px; font-weight: 500; }
    .note, .derived, .empty { color: var(--secondary-text-color); font-size: 13px; line-height: 1.45; }
    .why-g { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); } .why-col { padding: 0 16px; border-left: 1px solid var(--divider-color); display: flex; flex-direction: column; gap: 4px; }
    .why-col:first-child { padding-left: 0; border-left: 0; } .why-k { font-size: 12px; color: var(--secondary-text-color); letter-spacing: .04em; text-transform: uppercase; }
    .why-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; } .why-big { font-size: 20px; font-weight: 500; }
    .why-s { font-size: 13px; line-height: 1.5; color: var(--secondary-text-color); } .why-bar { position: relative; height: 10px; margin: 8px 0 6px; border-radius: 3px; background: color-mix(in srgb, var(--secondary-text-color) 25%, transparent); }
    .why-bar s { position: absolute; top: 0; bottom: 0; background: #009E73; opacity: 0.35; }
    .why-bar u { position: absolute; top: -4px; bottom: -4px; width: 1.5px; background: #009E73; } .why-bar i { position: absolute; top: -3px; bottom: -3px; width: 3px; border-radius: 1px; background: var(--primary-text-color); }   /* as the Energy flows' gauge: green the target (PAL.comfort), the content a line */
    .why-foot { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--divider-color); font-size: 13px; color: var(--secondary-text-color); } .why-foot b { color: var(--primary-text-color); font-weight: 500; }
    @media (max-width: 700px) { .why-g { grid-template-columns: 1fr; gap: 12px; } .why-col { padding: 0; border-left: 0; } }
    .derived { min-height: 1.4em; margin-top: 2px; }
    .text { font-size: 14px; line-height: 1.5; }
    .text ul { margin: 4px 0; padding-left: 20px; }
    .row2 { display: grid; grid-template-columns: minmax(0, 2fr) minmax(260px, 1fr); gap: var(--gap); align-items: start; }
    .grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(340px, 100%), 1fr)); gap: var(--gap); }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; }
    .chip { display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px 3px 6px; border-radius: 16px; background: var(--secondary-background-color, rgba(127,127,127,.1));
      font-size: 13px; cursor: pointer; white-space: nowrap; border: 1px solid transparent; }
    .chip ha-icon { --mdc-icon-size: 18px; }
    .tile ha-icon { --mdc-icon-size: 22px; color: var(--state-icon-color, var(--primary-color)); flex: none; }
    .chip ha-icon { color: var(--state-icon-color, var(--secondary-text-color)); }
    .chip.on ha-icon { color: var(--state-active-color, var(--primary-color)); }
    .chip.warn { border-color: var(--warning-color, #ffa600); } .chip.warn ha-icon { color: var(--warning-color, #ffa600); }
    .chip.bad { border-color: var(--error-color, #db4437); color: var(--error-color, #db4437); } .chip.bad ha-icon { color: var(--error-color, #db4437); }
    .chip.modechip select { border: 0; background: none; color: inherit; font: inherit; padding: 0; }
    .banner { border-radius: 10px; padding: 10px 14px; font-size: 14px; border: 1px solid; display: flex; gap: 10px; align-items: flex-start; }
    .banner.error ha-icon { color: var(--error-color, #db4437); } .banner.warning ha-icon { color: var(--warning-color, #ffa600); }
    .banner.error { border-color: var(--error-color, #db4437); background: rgba(219,68,55,.08); }
    .banner.warning { border-color: var(--warning-color, #ffa600); background: rgba(255,166,0,.08); }
    .banner.info { border-color: var(--primary-color, #03a9f4); background: rgba(3,169,244,.07); } .banner.info ha-icon { color: var(--primary-color, #03a9f4); }
    .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
    .tile { border: 1px solid var(--divider-color); border-radius: 10px; padding: 8px 10px; cursor: pointer; display: flex; gap: 8px; align-items: center; min-width: 0; }
    .tile .v { font-size: 16px; font-weight: 500; overflow-wrap: anywhere; } .tile .l { font-size: 12px; color: var(--secondary-text-color); overflow: hidden; text-overflow: ellipsis; }
    .settings .srow { display: flex; align-items: center; gap: 8px; padding: 5px 0; border-bottom: 1px solid var(--divider-color); font-size: 14px; }
    .settings .srow:last-child { border-bottom: 0; }
    .settings .sname { flex: 1; min-width: 0; cursor: pointer; } .sinfo { display: block; font-size: 12px; color: var(--secondary-text-color); }
    .tip { display: inline-flex; align-items: center; justify-content: center; flex: none; width: 18px; height: 18px; margin: 0 4px; border-radius: 50%;
      border: 1px solid var(--divider-color); color: var(--secondary-text-color); font: italic 600 11px/1 Georgia, serif; cursor: help; user-select: none; vertical-align: middle; }
    .tip:hover, .tip[aria-expanded="true"] { color: var(--primary-color); border-color: var(--primary-color); }
    .tip:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
    .tipbox { position: fixed; z-index: 20; display: none; max-width: min(380px, calc(100vw - 16px)); padding: 8px 10px; border-radius: 8px;
      background: var(--card-background-color, #fff); color: var(--primary-text-color); border: 1px solid var(--divider-color); box-shadow: 0 4px 16px rgba(0,0,0,.28);
      font-size: 13px; font-weight: 400; line-height: 1.45; text-align: left; white-space: normal; overflow-wrap: anywhere; }
    .tipbox.open { display: block; } .tipbox a.tip-open { color: var(--primary-color); cursor: pointer; text-decoration: underline; } .tipbox p { margin: 0 0 4px; } .tipbox ul { margin: 4px 0; padding-left: 18px; }
    details.sset > summary { cursor: pointer; font-size: 16px; font-weight: 500; padding: 2px 0; } details.sset[open] > summary { margin-bottom: 6px; }
    .settings .ssec { font-size: 12px; color: var(--secondary-text-color); margin-top: 8px; text-transform: uppercase; letter-spacing: .04em; }
    .settings input[type=number] { width: 84px; } .settings input, .settings select { font: inherit; color: var(--primary-text-color); background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 6px; padding: 2px 4px; }
    .settings .unit { color: var(--secondary-text-color); font-size: 12px; min-width: 32px; }
    select.mode { font: inherit; font-size: 13px; border-radius: 14px; padding: 3px 6px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
    .example { font-size: 11px; color: var(--secondary-text-color); border: 1px dashed var(--divider-color); border-radius: 8px; padding: 1px 6px; margin-left: auto; }
    .picker { display: flex; flex-direction: column; gap: 6px; margin-bottom: 8px; }
    .picker .grp { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; } .picker .gl { font-size: 12px; color: var(--secondary-text-color); width: 110px; }
    details.sub { border-top: 1px solid var(--divider-color); margin-top: 8px; padding-top: 4px; } details.sub > summary { cursor: pointer; font-weight: 500; padding: 4px 0; }
    .chart { width: 100%; min-width: 0; }
    .wheelhint { position: absolute; left: 50%; top: 40%; transform: translate(-50%, -50%); z-index: 5; pointer-events: none; max-width: 90%; text-align: center;
      background: var(--primary-text-color); color: var(--card-background-color, #fff); opacity: 0.88; border-radius: 8px; padding: 6px 12px; font-size: 13px; transition: opacity 0.6s; }
    .wheelhint.out { opacity: 0; }
    .uplot { font-family: inherit; width: 100% !important; }
    .u-legend { font-size: 12px; text-align: left; color: var(--secondary-text-color); margin: 2px 0 0; }
    .curtime { position: absolute; bottom: 2px; pointer-events: none; white-space: nowrap; font-size: 11px; font-weight: 500; font-variant-numeric: tabular-nums;
      padding: 1px 5px; border-radius: 4px; background: var(--card-background-color); color: var(--primary-text-color); border: 1px solid var(--divider-color); }
    .notime .u-legend .u-series:first-child { display: none; }   /* no "Time" row: the range line and the x axis show it */
    .u-legend .u-series > * { padding: 1px 4px; } .u-legend tr { margin-right: 6px; } .u-legend .u-marker { width: .9em; height: .9em; }
    .u-select { background: rgba(127,127,127,.15); }
    /* the Energy flows card: a flat schematic, the panel's colours and fonts */
    .ef-svg { width: 100%; } .ef-draw { display: block; width: 100%; max-width: 1180px; height: auto; margin: 0 auto; font-family: inherit; }
    .ef-time { display: flex; flex-direction: column; gap: 4px; margin-bottom: 6px; }
    .ef-ctl { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; } .ef-when { font-size: 13px; font-weight: 500; font-variant-numeric: tabular-nums; }
    .ef-when.plan { color: var(--primary-color); }
    .ef-strip { display: flex; align-items: flex-end; gap: 1px; height: 26px; padding: 0 2px; border-bottom: 1px solid var(--divider-color); cursor: pointer; outline-offset: 2px; }
    .ef-strip:focus-visible { outline: 2px solid var(--primary-color); }
    .ef-h { flex: 1 1 0; min-width: 3px; height: 100%; display: flex; align-items: flex-end; border-radius: 2px 2px 0 0; }
    .ef-h i { display: block; width: 100%; border-radius: 2px 2px 0 0; opacity: .75; } .ef-h:hover i { opacity: 1; }
    .ef-h.on { box-shadow: inset 0 0 0 2px var(--primary-text-color); } .ef-h.on i { opacity: 1; }
    .ef-now { flex: none; width: 3px; height: 100%; background: var(--primary-text-color); opacity: .45; margin: 0 2px; border-radius: 1px; } .ef-now.on { opacity: 1; }
    .ef-axis { display: flex; justify-content: space-between; font-size: 11px; color: var(--secondary-text-color); }
    .ef-box { fill: var(--card-background-color, #fff); stroke: var(--divider-color); stroke-width: 1; } .ef-box.model, .ef-pill.model { stroke-dasharray: 4 3; stroke: var(--secondary-text-color); }
    .ef-lab { font-size: 11px; fill: var(--secondary-text-color); } .ef-val { font-size: 15px; font-weight: 500; fill: var(--primary-text-color); font-variant-numeric: tabular-nums; }
    .ef-val.big { font-size: 19px; } .ef-sub { font-size: 11px; fill: var(--secondary-text-color); } .ef-stamp { font-size: 11px; font-weight: 600; letter-spacing: .06em; }
    .ef-pill { fill: var(--card-background-color, #fff); stroke: var(--divider-color); } .ef-pl { font-size: 12px; fill: var(--secondary-text-color); } .ef-pv { font-weight: 600; fill: var(--primary-text-color); }
    .ef-arrow { opacity: .8; } .ef-head { opacity: .8; } .ef-a:hover .ef-arrow, .ef-a:hover .ef-head, .ef-a:focus .ef-arrow, .ef-a:focus .ef-head { opacity: 1; }
    .ef-part circle, .ef-part rect, .ef-part polygon, .ef-part ellipse { fill: var(--card-background-color, #fff); stroke: var(--secondary-text-color); stroke-width: 1.5; }
    .ef-part ellipse { fill: none; } .ef-part .hub { fill: var(--secondary-text-color); } .ef-part .fin, .ef-part .ln { stroke: var(--secondary-text-color); stroke-width: 1; fill: none; }
    .ef-part.ef-tank rect { stroke-width: 1.5; } .ef-gauge .ef-mark { fill: var(--primary-text-color); stroke: none; } .ef-gauge .ef-zl { stroke-width: 1.5; } .ef-gauge rect.model { fill: none; stroke: var(--secondary-text-color); stroke-dasharray: 4 3; } .ef-mid { stroke: var(--secondary-text-color); stroke-width: 1; }
    .ef-house { pointer-events: none; } .ef-gauge rect.model { pointer-events: all; }   /* the whole bar answers, not only its coloured zones */   /* the outline only: the arrows, pills and boxes under it keep their hover and click */
    .ef-house .roof { fill: none; stroke: var(--divider-color); stroke-width: 2; stroke-linejoin: round; } .ef-house .walls { fill: var(--secondary-background-color, rgba(127,127,127,.08)); fill-opacity: .35; stroke: var(--divider-color); stroke-width: 2; }
    .ef-ref { fill: none; stroke-width: 3; opacity: .55; } .ef-chev { fill: none; stroke-width: 2.5; stroke-linecap: round; stroke-linejoin: round; } .ef-pipe { fill: none; stroke-width: 7; stroke-linecap: round; stroke-linejoin: round; opacity: .35; } .ef-tank .ef-coil { stroke-width: 3; opacity: .9; } .ef-tank .ef-flow { stroke-width: 2; stroke-dasharray: 0.1 7.9; }
    .ef-halo { fill: none; stroke: var(--card-background-color, #fff); stroke-width: 13; stroke-linejoin: round; }
    .ef-flow { fill: none; stroke-width: 3; stroke-linecap: round; stroke-linejoin: round; stroke-dasharray: 0.1 11.9; animation: none; }
    .ef-anim .ef-flow { animation: ef-dash 1s linear infinite; } .ef-flow.ef-rf { stroke-width: 2.5; } .ef-anim .ef-flow.still { animation: none; }
    .ef-ctl .ef-wxbtn { margin-left: auto; } .ef-nowx .ef-wx { display: none; }
    @keyframes ef-dash { to { stroke-dashoffset: -24; } }
    .ef-spin, .ef-flame, .ef-glow, .ef-gust { animation: none; } .ef-flame { transform-box: fill-box; transform-origin: 50% 100%; }
    .ef-anim .ef-spin { animation: ef-spin 1s linear infinite; } .ef-anim .ef-flame { animation: ef-flicker .8s ease-in-out infinite alternate; }
    .ef-anim .ef-glow { animation: ef-glow 1.6s ease-in-out infinite alternate; } .ef-anim .ef-gust { animation: ef-gust 1s linear infinite; }
    .ef-anim .ef-spin.still, .ef-anim .ef-flame.still, .ef-anim .ef-glow.still, .ef-anim .ef-gust.still { animation: none; }
    @keyframes ef-spin { to { transform: rotate(360deg); } } @keyframes ef-flicker { from { transform: scale(1, 1); opacity: .85; } to { transform: scale(.86, 1.12); opacity: 1; } }
    @keyframes ef-glow { from { opacity: .5; } to { opacity: 1; } } @keyframes ef-gust { to { stroke-dashoffset: -30; } }
    .ef-wx { pointer-events: none; } .ef-wx.ef-hit, .ef-frost { pointer-events: all; }
    .ef-anim .ef-drift { animation: ef-drift 20s ease-in-out infinite alternate; } .ef-anim .ef-drop { animation: ef-fall 1s linear infinite; }
    .ef-anim .ef-flake { animation: ef-flake 5s linear infinite; } .ef-anim .ef-fog { animation: ef-fog 10s ease-in-out infinite alternate; }
    .ef-flash { opacity: .8; } .ef-anim .ef-flash { animation: ef-flash 7s linear infinite; } .ef-ray { animation: none; } .ef-anim .ef-ray { animation: ef-glow 2.2s ease-in-out infinite alternate; }
    @keyframes ef-drift { from { transform: translateX(-24px); } to { transform: translateX(24px); } }
    @keyframes ef-fall { from { transform: translate(var(--x0), var(--y0)); opacity: 0; } 12% { opacity: 1; } to { transform: translate(var(--x1), var(--y1)); opacity: .9; } }
    @keyframes ef-flake { from { transform: translate(var(--x0), var(--y0)); opacity: 0; } 12% { opacity: 1; } 50% { transform: translate(calc((var(--x0) + var(--x1)) * .5 + 5px), calc((var(--y0) + var(--y1)) * .5)); } to { transform: translate(var(--x1), var(--y1)); opacity: .9; } }
    @keyframes ef-fog { from { transform: translateX(-20px); } to { transform: translateX(20px); } }
    @keyframes ef-flash { 0%, 92%, 95%, 100% { opacity: 0; } 93%, 94.5% { opacity: .9; } }
    .ef-bunny { visibility: hidden; } .ef-anim .ef-bunny { visibility: visible; animation: ef-bunrun 22s linear infinite; } .ef-anim .ef-hop { animation: ef-hop .55s ease-out infinite; }
    @keyframes ef-bunrun { 0% { transform: translate(var(--x1), 0) scale(1); } 40%, 100% { transform: translate(var(--x0), 0); } } @keyframes ef-hop { 0%, 100% { transform: translateY(0); } 45% { transform: translateY(-9px); } }
    .ef-santa { visibility: hidden; } .ef-anim .ef-santa { visibility: visible; animation: ef-sleigh 18s linear infinite; }
    @keyframes ef-sleigh { 0% { transform: translate(var(--x0), 0); } 15% { transform: translate(calc(var(--x0) * .78 + var(--x1) * .22), -6px); } 30% { transform: translate(calc(var(--x0) * .56 + var(--x1) * .44), 4px); } 45% { transform: translate(calc(var(--x0) * .34 + var(--x1) * .66), -5px); } 60%, 100% { transform: translate(var(--x1), 0); } }
    .ef-heart { stroke: #ec407a; stroke-width: 2; } .ef-anim .ef-heart { animation: ef-beat 1.4s ease-in-out infinite; transform-box: fill-box; transform-origin: center; }
    @keyframes ef-beat { 0%, 40%, 100% { transform: scale(1); } 15% { transform: scale(1.04); } 25% { transform: scale(.99); } }
    .ef-anim .ef-bulb { animation: ef-twinkle 1.6s ease-in-out infinite alternate; } @keyframes ef-twinkle { from { opacity: .35; } to { opacity: 1; } }
    .ef-burst { opacity: .85; transform-box: fill-box; transform-origin: center; } .ef-anim .ef-burst { animation: ef-burst 4.4s ease-out infinite; opacity: 0; }
    @keyframes ef-burst { 0% { transform: scale(.2); opacity: 0; } 6% { opacity: 1; } 30% { transform: scale(1); opacity: .9; } 45%, 100% { transform: scale(1.15); opacity: 0; } }
    .ef-part .ef-own { fill: none; stroke: var(--secondary-text-color); stroke-width: 1.2; stroke-dasharray: 3 2; } .ef-gl { stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
    .ef-aim { fill-opacity: 0.35; stroke: none; } .ef-track { fill: var(--divider-color); } .ef-mark { fill: var(--primary-text-color); } .ef-bolt { fill: var(--secondary-text-color); }
    .ef-hit { cursor: pointer; outline: none; } .ef-hit:focus-visible .ef-box, .ef-hit:focus-visible .ef-pill, .ef-hit:focus-visible circle, .ef-hit:focus-visible rect { stroke: var(--primary-color); stroke-width: 2; }
    a { color: var(--primary-color); }
    .hide { display: none !important; }
    .reloading { margin: 6px 12px 0; padding: 6px 10px; border-radius: 6px; font-size: 13px; background: rgba(245, 166, 35, 0.16); color: var(--primary-text-color); }
    .settings .ro { flex: 2; min-width: 0; color: var(--secondary-text-color); overflow-wrap: anywhere; }
    @container (max-width: 860px) { .row2 { grid-template-columns: 1fr; } .grid2 { grid-template-columns: 1fr; } .picker .gl { width: 100%; } .card { padding: 10px; } }
    @media (max-width: 600px) { .wrap { padding: 8px; --gap: 8px; } .bar .title { font-size: 18px; } }
  `;

  const TABS = [['now', 'Now & plan'], ['hp', 'Heat pump'], ['cost', 'Costs'], ['weather', 'Weather'], ['learned', 'What it learned'], ['explore', 'Explore'], ['settings', 'Settings'], ['contribute', 'Contribute']];

  const RETRY_MS = 5000;   // panel_data not answered: asked again after this

  class HeishaOptPanel extends HTMLElement {
    constructor() { super(); this._hass = null; this.ws = { sources: {}, entities: {}, attributes: {}, notices: [] }; this.charts = new Map(); this.blocks = []; this.syncing = false; this.tab = LS.get('tab', 'now'); }
    set hass(hs) { const first = !this._hass; this._hass = hs; if (hs && hs.config) TZ = hs.config.time_zone;
      if (hs) LOC = { time_format: hs.locale ? hs.locale.time_format : null, language: (hs.locale && hs.locale.language) || hs.language || null };
      if (first) this._init(); else this._onHass(); }
    get hass() { return this._hass; }
    set narrow(v) { this._narrow = v; if (this._menu) this._menu.narrow = v; }
    set panel(p) { this._panelInfo = p; }
    set route(r) { /* one page */ }
    connectedCallback() { if (this._built && !this._timer) this._startTimers(); }
    disconnectedCallback() { clearInterval(this._timer); this._timer = null; if (this._ro) this._ro.disconnect(); }

    // ---- lookups
    E(key) { return (this.ws.entities || {})[key] || 'sensor.wpo_' + key; }
    Ed(key, dom) { return (this.ws.entities || {})[key] || dom + '.wpo_' + key; }
    S(key) { return (this.ws.sources || {})[key]; }
    st(eid) { return eid && this._hass ? this._hass.states[eid] : undefined; }
    sv(eid) { const s = this.st(eid); return s ? num(s.state) : null; }
    attr(key) { const s = this.st(this.E(key)); if (s && s.attributes) return s.attributes; const w = (this.ws.attributes || {})[key]; return (w && w.attributes) || {}; }
    resolve(ref) {
      if (!ref) return null; const [k, v] = [ref.slice(0, 1), ref.slice(2)];
      if (k === 'S') return this.S(v);
      if (k === 'E') { const id = (this.ws.entities || {})[v]; if (id) return id; for (const d of ['sensor', 'number']) if (this.st(d + '.wpo_' + v)) return d + '.wpo_' + v; return 'sensor.wpo_' + v; }
      if (k === 'X' && v === 'hp_target') { const o = this.S('outlet'); const t = o && o.replace(/outlet_temp$/, 'target_temp'); return t && t !== o && this.st(t) ? t : null; }
      return null;
    }
    seriesAvailable(d) {
      if (d.when && !d.when(this)) return false;
      const s = d.src; if (s.plan || s.derived || s.wx != null) return true;
      const e = this.resolve(s.hist || s.ahist); return !!(e && this.st(e)) || !!(s.alt && this.st(this.resolve(s.alt)));
    }
    moreInfo(eid) { if (eid) this.dispatchEvent(new CustomEvent('hass-more-info', { detail: { entityId: eid }, bubbles: true, composed: true })); }
    // the own corrected values: the water readings' correction now ('on', 'off' with the switch off, 'none' before
    // an offset estimate; null: no Corrected flow temperature sensor), the air at the outdoor unit
    waterCorr() {
      const s = this.st(this.E('corrected_flow_temperature')); if (!s || num(s.state) == null) return null;
      if (this.setting('correct_water_temps', 'switch') === false) return 'off';
      return num((s.attributes || {}).water_offset_k) ? 'on' : 'none';
    }
    waterLabel(name, legend) {                         // legend: corrected is the norm there, so unsaid
      const c = this.waterCorr();
      return T(name) + (c === 'on' ? (legend ? '' : T(' (corrected)')) : c === 'off' ? T(' (uncorrected: correction off)') : c === 'none' ? T(' (uncorrected: no offset estimate yet)') : T(' (raw HeishaMon)'));
    }
    airOn() { const s = this.st(this.E('outdoor_air')); return !!s && num(s.state) != null; }
    get narrowScreen() { return (this.clientWidth || 1000) < 600; }
    get theme() {
      if (this._theme) return this._theme;
      const cs = getComputedStyle(this), v = (n, d) => (cs.getPropertyValue(n) || '').trim() || d;
      const dark = this.darkOn();
      this._theme = { dark, text: v('--secondary-text-color', dark ? '#aaa' : '#666'), grid: dark ? 'rgba(255,255,255,0.10)' : 'rgba(0,0,0,0.08)', font: v('--ha-font-family-body', 'Roboto, sans-serif'),
        meas: dark ? '#b4b3ad' : '#76756f', measDark: dark ? '#e0dfd9' : '#4a4944', measLight: dark ? '#7c7b76' : '#b3b2ac', shadeMeas: dark ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.06)' };
      return this._theme;
    }
    get themeKey() { return this.theme.dark ? 'd' : 'l'; }
    haDark() { return !!(this._hass && this._hass.themes && this._hass.themes.darkMode); }
    darkOn() { const o = THEME.get(); return o ? o === 'dark' : this.haDark(); }      // the effective scheme
    toggleTheme() {                                    // flip; back to Home Assistant's own: follow it again
      const dark = !this.darkOn(); THEME.set(dark === this.haDark() ? null : dark ? 'dark' : 'light'); this.applyTheme();
    }
    applyTheme() {                                     // the override's colours on the host; the graphs redrawn on a change
      const dark = this.darkOn(), cls = dark === this.haDark() ? '' : dark ? 'force-dark' : 'force-light';
      this.classList.toggle('force-dark', cls === 'force-dark'); this.classList.toggle('force-light', cls === 'force-light');
      if (this.$themeBtn) this.$themeBtn.setAttribute('aria-label', T(dark ? T('Switch to light') : T('Switch to dark')));
      if (this._theme && (this._theme.dark !== dark || this._themeCls !== cls)) { this._theme = null; if (this._built) { this.refreshCharts(true); this.refreshXY(); } }
      this._themeCls = cls;
    }

    // ---- build
    async _init() {
      this.attachShadow({ mode: 'open' });
      const base = (this._panelInfo && this._panelInfo.config && this._panelInfo.config.static) || '/wp_optimizer_panel';
      const cfg = (this._panelInfo && this._panelInfo.config) || {}, ver = cfg.asset || cfg.version || '';   // asset: the files' hash (ha/panel.py asset_tag)
      await loadI18n(base, ver);                     // before anything is built: every text goes through T()
      if (I18N.lang !== 'en') this.setAttribute('lang', I18N.lang);
      this.shadowRoot.append(h('style', {}, STYLE));
      this._menu = h('ha-menu-button'); this._menu.hass = this._hass; this._menu.narrow = this._narrow;
      this.$badges = h('div', { class: 'chips' });
      this.$themeBtn = h('button', { class: 'themebtn', type: 'button', title: 'Light / dark, in this browser (click back to follow Home Assistant)', onclick: () => this.toggleTheme() }, h('ha-icon', { icon: 'mdi:theme-light-dark' }));
      this.applyTheme();
      this.$tabs = h('div', { class: 'tabs' }, TABS.map(([id, l]) => h('button', { class: 'tab', 'data-tab': id, onclick: () => this.showTab(id) }, l)));
      this.$zoom = this.zoomBar();
      this.$status = h('div', { class: 'hstatus' });       // the status chips: right below the title, above the tabs
      this.$reload = h('div', { class: 'reloading hide', role: 'status', 'aria-live': 'polite' });   // after an options change
      this.shadowRoot.append(h('div', { class: 'top' }, h('div', { class: 'bar' }, this._menu, h('div', { class: 'title' }, h('span', { class: 'logo', role: 'img', 'aria-label': 'HeishaOpt', title: 'HeishaOpt', style: `--logo:url("${base}/heishaopt-logo.svg?v=${ver}")` }), cfg.version ? h('span', { class: 'ver', title: 'HeishaOpt version' }, cfg.version) : null), this.$badges, this.$themeBtn), this.$status, this.$reload, this.$tabs, this.$zoom));
      this.$wrap = h('div', { class: 'wrap' });
      this.$tip = h('div', { class: 'tipbox', role: 'tooltip', id: 'wpo-tip' });
      this.shadowRoot.append(this.$wrap, this.$tip);
      this.shadowRoot.addEventListener('pointerdown', (e) => { if (this._tipAt && !e.composedPath().some((n) => n === this._tipAt || n === this.$tip)) this.tipClose(); });
      this.shadowRoot.addEventListener('keydown', (e) => { if (e.key === 'Escape' && this._tipAt) this.tipClose(); });
      const openTip = (e) => { const a = e.target.closest && e.target.closest('a.tip-open'); if (!a) return; e.preventDefault(); e.stopPropagation(); this.tipClose(); this.moreInfo(a.dataset.eid); };
      this.$tip.addEventListener('click', openTip); this.$tip.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') openTip(e); });
      window.addEventListener('scroll', () => this.tipScroll(), true);
      this.store = new DataStore(this);
      this.view = new View(this);
      // Home Assistant can take a while to answer (busy, or HeishaOpt reloading): say so instead of an empty page
      const waiting = setTimeout(() => { this.$reload.textContent = T('Waiting for an answer from Home Assistant…'); this.$reload.classList.remove('hide'); }, 1500);
      try { await loadUPlot(base, ver); } catch (e) { this.$wrap.append(h('div', { class: 'banner error' }, T('The chart library could not be loaded: ') + e)); }
      await this.fetchPanelData();
      while (this.ws.error) {                          // no answer: the pages need one, so ask again until it comes
        clearTimeout(waiting);
        this.$reload.textContent = T('HeishaOpt did not answer the panel (') + this.ws.error + T('). Trying again…'); this.$reload.classList.remove('hide');
        await new Promise((r) => setTimeout(r, RETRY_MS));
        if (this.isConnected) await this.fetchPanelData();
      }
      clearTimeout(waiting); this.$reload.classList.add('hide');
      this.view.apply();
      this.$banner = h('div', { class: 'banners' });
      this.$pages = {}; for (const [id] of TABS) this.$pages[id] = h('div', { class: 'page hide', style: 'display:flex;flex-direction:column;gap:var(--gap)' });
      this.$wrap.append(this.$banner, ...Object.values(this.$pages));
      this.buildPages();
      this._built = true;
      // width changes only: on iOS a height change (the browser bars, a redrawn card) fires it too, and resizing then
      // changes the height again, a loop that keeps the page jumping
      this._roW = null;
      this._ro = new ResizeObserver((es) => { const w = Math.round(es[0].contentRect.width); if (w === this._roW) return; this._roW = w;
        for (const c of this.charts.values()) c.resize(); for (const x of this.xy || []) x.resize(); });
      this._ro.observe(this.$wrap);
      this.showTab(TABS.some((t) => t[0] === this.tab) ? this.tab : 'now');
      this._onHass(true);
      this._startTimers();
    }
    _startTimers() {
      this._timer = setInterval(async () => { await this.store.tail(); this.refreshCharts();
        // after a restart the house's values come later than the panel's first fetch: fetch again until they are there
        if (this.flowLoading() && this.tab === 'now' && !document.hidden) { await this.fetchPanelData(); for (const b of this.blocks) if (b.isConnected !== false) b.update(); }
      }, 60000);
    }
    // the Energy flows card without the house's values yet: no data, or fitted but no room or plan step (ha/energy_flow.py)
    flowLoading() { const d = this.ws.energy_flow; return !d || (!!d.fitted && !(d.now && d.now.house)); }
    async fetchPanelData() {
      try { this.ws = Object.assign({ sources: {}, entities: {}, attributes: {}, notices: [] }, await this._hass.callWS({ type: 'wp_optimizer/panel_data' })); }
      catch (e) {
        this.ws.error = errText(e);
        if (this._built && !this._retryT) this._retryT = setTimeout(async () => {   // the message goes by itself once it answers
          this._retryT = null; if (!this.isConnected) return;
          await this.fetchPanelData(); this._onHass(true); this.refreshCharts(); }, RETRY_MS);
      }
      if (this.ws.currency && this.ws.currency.sign) { CUR.sign = this.ws.currency.sign; CUR.sub = this.ws.currency.sub || CUR.sub; CUR.after = !!this.ws.currency.after; }
      this.setAir();
      this._planAt = this.attr('plan_heat').generated_at; this._fitAt = this.attr('fit_status').fitted_at;
      setSrc(this.srcKind());
    }
    setAir() { const a = this.ws.air; AIR.p = a && this.airOn() && ['offset', 'sun', 'wind', 'wind_ref'].every((k) => num(a[k]) != null) ? a : null; }
    // a setting: its entity's state, else (setup / Configure settings, no entity since step 8) the value from panel_data
    // a setting's entity, unless it is a leftover of a setting that moved to Configure / the setup in step 8 (e.g. an
    // orphaned switch.wpo_correct_water_temps or switch.wpo_use_alt, unavailable): then the panel_data value counts
    liveSt(key, dom) { const s = this.st(this.Ed(key, dom)); return s && /^(unavailable|unknown)$/.test(s.state) && key in (this.ws.settings || {}) ? undefined : s; }
    setting(key, dom) { const st = this.liveSt(key, dom); if (st) return dom === 'switch' ? st.state === 'on' : st.state; const v = (this.ws.settings || {})[key]; return v === undefined ? null : v; }
    srcKind() { const k = this.setting('hybrid_source', 'select'); return k in SRC_KINDS ? k : null; }
    _onHass(force) {
      if (this._menu) this._menu.hass = this._hass;
      if (!this._built) return;
      this.applyTheme();                               // Home Assistant's scheme changed, or this browser's choice
      const t = Date.now(); if (!force && t - (this._lastUi || 0) < 2000) { clearTimeout(this._uiT); this._uiT = setTimeout(() => this._onHass(true), 2000); return; }
      this._lastUi = t;
      if (this.srcKind() !== SRC.kind) { setSrc(this.srcKind()); this.refreshCharts(); }
      const air = AIR.p, ck = this.waterCorr() + '|' + this.airOn(); this.setAir();   // corrected or raw: relabel the graphs
      if (air !== AIR.p || (this._corrKey !== undefined && ck !== this._corrKey)) this.refreshCharts(); this._corrKey = ck;
      this.renderStatus();
      for (const b of this.blocks) if (b.isConnected !== false) b.update();
      const pa = this.attr('plan_heat').generated_at, fa = this.attr('fit_status').fitted_at;
      if (pa !== this._planAt || fa !== this._fitAt) { this._planAt = pa; this._fitAt = fa; this.fetchPanelData().then(() => { this.refreshCharts(); this.refreshXY(); }); }
    }
    showTab(id) {
      this.tipClose();                                                   // a tooltip of the page left behind
      this.tab = id; LS.set('tab', id);
      for (const b of this.$tabs.children) b.classList.toggle('on', b.dataset.tab === id);
      for (const [k, el] of Object.entries(this.$pages)) el.classList.toggle('hide', k !== id);
      this.$zoom.classList.toggle('hide', !['now', 'hp', 'cost', 'weather', 'explore'].includes(id));
      this.refreshCharts(); this.refreshXY();
    }

    zoomBar() {
      this.$range = h('span', { class: 'range' });
      this.$hover = h('span', { class: 'hover' });         // the time under the cursor while going through a graph
      const bar = h('div', { class: 'zoom' }, h('span', { class: 'note' }, 'Zoom:'),
        VIEW_PRESETS.map(([n]) => h('button', { 'data-p': n, onclick: () => this.view.setPreset(n) }, n)),
        h('button', { onclick: () => this.view.reset(), title: 'Back to the default view (double-click a graph does the same)' }, 'Reset'),
        this.tip('Drag across a graph to zoom in. Ctrl/⌘ + wheel or a trackpad pinch zooms, a sideways swipe pans; two fingers pinch on a phone. A double-click on a graph resets.', 'How to zoom'),
        this.$hover, this.$range);
      return bar;
    }
    hoverTime(t) { if (this.$hover) this.$hover.textContent = t == null || !isFinite(t) ? '' : tf(t, 'dhm'); }
    onView(src) {
      for (const b of this.$zoom.querySelectorAll('button[data-p]')) b.classList.toggle('on', b.dataset.p === this.view.preset);
      this.$range.textContent = tf(this.view.x0, 'dhm') + ' – ' + tf(this.view.x1, 'dhm');
      this.syncing = true;
      for (const c of this.charts.values()) if (c !== src && c.u && c.el.isConnected && c.el.offsetParent !== null) c.u.setScale('x', { min: this.view.x0, max: this.view.x1 });
      this.syncing = false;
      const need = this._ctx ? (bucketFor(this.view.x1 - this.view.x0) !== this._ctx.step || this.view.x0 < this._ctx.g0 || this.view.x1 > this._ctx.g1) : true;
      if (need) { clearTimeout(this._vT); this._vT = setTimeout(() => this.refreshCharts(), 250); }
    }

    // ---- data for the time graphs: one grid for all, refreshed when the zoom needs it
    visibleCharts() { return [...this.charts.values()].filter((c) => c.el.isConnected && c.el.closest('.page') && !c.el.closest('.page').classList.contains('hide') && !c.el.closest('.card.hide') && !(c.el.closest('details') && !c.el.closest('details').open)); }
    async refreshCharts(rebuild) {
      if (!window.uPlot || !this._built) return;
      const charts = this.visibleCharts(); if (!charts.length) return;
      if (rebuild) for (const c of this.charts.values()) c.key = null;   // build() recreates it once the data is in (#35)
      const { x0, x1 } = this.view, span = x1 - x0, step = bucketFor(span), n = nowS();
      const g0 = Math.floor((x0 - span * 0.25) / step) * step, g1 = Math.ceil((x1 + span * 0.25) / step) * step;
      // raw history when zoomed in; the recorder's 5-minute statistics (kept ~10 days) for 15-minute buckets; hourly
      // statistics beyond; the last 2 hours from history on top of statistics (they lag up to an hour)
      const tier = step <= 300 ? 'hist' : step === 900 ? '5minute' : 'hour';
      const ids = new Set();
      for (const c of charts) for (const d of c.defs()) for (const s of [d, ...(d.src.derived ? [SERIES.elec_m, SERIES.price_m] : [])]) {
        if (s.src.hist) { ids.add(this.resolve(s.src.hist)); if (s.src.alt) ids.add(this.resolve(s.src.alt)); }
      }
      for (const r of ['S:compressor_freq', 'S:three_way_valve', 'S:defrost', 'E:house_heat_power']) ids.add(this.resolve(r));
      ids.delete(null); ids.delete(undefined);
      const ahist = new Set(); for (const c of charts) for (const d of c.defs()) if (d.src.ahist) ahist.add(this.resolve(d.src.ahist));
      const tasks = [];
      if (tier === 'hist') tasks.push(this.store.history([...ids], g0, Math.min(g1, n)));
      else tasks.push(this.store.stats([...ids], g0, Math.min(g1, n), tier), this.store.history([...ids], n - 2 * H, n));
      if (span <= 10 * D) tasks.push(this.store.history([...ahist], g0, Math.min(g1, n), true));
      if (charts.some((c) => c.defs().some((d) => d.src.wx != null))) tasks.push(this.store.weather(g0, Math.min(g1, n)));
      await Promise.all(tasks);
      if (tier !== 'hist') {                          // entities without statistics (settings, text states): their history
        const no = [...ids].filter((e) => this.store.noStats.has(e)); if (no.length) await this.store.history(no, Math.max(g0, n - 10 * D), Math.min(g1, n));
      }
      const grid = []; for (let t = g0; t < g1; t += step) grid.push(t);
      this._ctx = this.makeCtx(grid, step, tier, g0, g1);
      for (const c of charts) { try { c.build(this._ctx); } catch (e) { console.error('HeishaOpt chart', c.id, e); } }
      this.onView(null);
    }
    makeCtx(grid, step, tier, g0, g1) {
      const self = this, cache = new Map(), rows = this.attr('plan_heat').plan || [], dt = rowDt(rows), n = nowS();
      PW.off = num(this.attr('plan_heat').water_offset_k) || 0;   // the plan's water onto the corrected (true) scale
      const planEnd = rows.length ? isoS(rows[rows.length - 1].start) + dt : 0;
      const planPts = (f, atEnd) => rows.map((r, i) => [isoS(r.start) + (atEnd ? dt : 0), num(f(r, i, rows))]);
      const histPts = (eid, d) => {
        if (!eid) return null;
        const st = this.st(eid), unit = st && st.attributes ? st.attributes.unit_of_measurement : '', src = d.src;
        const allIn = this.priceAllIn();
        const conv = (v) => { let x = num(v); if (x == null) return null; x *= convFactor(unit, d.unit); if (src.price) x = allIn(x); if (src.zeroNull && !(x > 0)) return null; return x; };
        let raw = this.store.hist(eid);
        if (tier !== 'hist' && !this.store.noStats.has(eid)) {
          const per = tier === 'hour' ? H : 300, sp = this.store.stat(eid, tier), end = sp.length ? sp[sp.length - 1][0] + per : -Infinity;
          const pts = isEnergy(unit) ? sp.map((p) => [p[0], p[4] == null ? null : p[4] * energyToKwh(unit) * H / per]) : sp.map((p) => [p[0], conv(p[1])]);
          raw = raw.filter((p) => p[0] >= end);
          if (isEnergy(unit) || !raw.length) return { pts, hold: per };
          return { pts, hold: per, tail: raw.map((p) => [p[0], conv(p[1])]) };   // the readings after the last statistic
        }
        if (isEnergy(unit)) {                        // a kWh counter: its rate in kW
          const out = []; for (let i = 1; i < raw.length; i++) { const a = num(raw[i - 1][1]), b = num(raw[i][1]), dtt = raw[i][0] - raw[i - 1][0]; if (a != null && b != null && dtt > 0 && b >= a) out.push([raw[i - 1][0], (b - a) * energyToKwh(unit) * H / dtt]); }
          return { pts: out, hold: 1800 };
        }
        return { pts: raw.map((p) => [p[0], conv(p[1])]), hold: Infinity };
      };
      const ctx = {
        grid, step, tier, g0, g1, rows,
        get(id) {
          if (cache.has(id)) return cache.get(id);
          const d = SERIES[id]; let v = new Array(grid.length).fill(null);
          try {
            const s = d.src;
            if (s.derived) v = s.derived(ctx);
            else if (s.ahist) {
              const eid = self.resolve(s.ahist), past = self.store.hist(eid, true).map((p) => [p[0], num(p[1] && p[1][s.a])]);
              const fut = s.plan ? planPts(s.plan, s.atEnd) : [];
              const t0f = fut.length ? fut[0][0] : n, pts = past.filter((p) => p[0] < t0f).concat(fut);
              v = resample(pts, grid, step, s.plan ? planEnd + (s.atEnd ? dt : 0) : n);
            } else if (s.plan) v = resample(planPts(s.plan, s.atEnd), grid, step, planEnd + (s.atEnd ? dt : 0));
            else if (s.wx != null) v = resample(self.store.wx(s.wx), grid, step, n, H);
            else if (s.price && self.tariffKind() !== 'dynamic') v = grid.map((t) => t < n ? self.tariffPrice(Math.min(t + step / 2, n - 1)) : null);
            else if (s.hist) {
              let hp = histPts(self.resolve(s.hist), d);
              if ((!hp || !hp.pts.length) && s.alt) hp = histPts(self.resolve(s.alt), d);
              if (hp) v = resample(hp.pts, grid, step, s.extend ? Math.max(n, planEnd) : n, hp.hold);
              if (hp && hp.tail) { const t = resample(hp.tail, grid, step, s.extend ? Math.max(n, planEnd) : n); v = v.map((x, i) => t[i] != null && (x == null || grid[i] + step > hp.tail[0][0]) ? t[i] : x); }
            }
          } catch (e) { console.error('HeishaOpt series', id, e); }
          cache.set(id, v); return v;
        },
        planAt(t) { for (let i = rows.length - 1; i >= 0; i--) if (isoS(rows[i].start) <= t) return t < isoS(rows[i].start) + dt ? rows[i] : null; return null; },
      };
      // shading and marks
      const fe = this.resolve('S:compressor_freq'), fhp = fe ? histPts(fe, { src: {}, unit: 'Hz' }) : null;
      ctx.runM = fhp ? resample(fhp.pts, grid, step, n, fhp.hold, 'max').map((v) => v > 0 ? 1 : 0) : ctx.get('heat_m').map((v) => v > 0.3 ? 1 : 0);
      ctx.runP = resample(planPts((r) => notLow(r) ? 1 : 0), grid, step, planEnd, Infinity, 'max');
      ctx.lowP = resample(planPts((r) => isLow(r) ? 1 : 0), grid, step, planEnd, Infinity, 'max');
      const flag = (ref, re) => { const e = this.resolve(ref); if (!e || tier === 'hour') return grid.map(() => 0); return resample(this.store.hist(e).map((p) => [p[0], re.test(String(p[1])) ? 1 : 0]), grid, step, n, Infinity, 'max'); };
      ctx.hw = flag('S:three_way_valve', /^(tank|dhw|hot.?water|on|1|true)$/i);
      ctx.defrost = flag('S:defrost', /^(on|1|true|defrost.*)$/i);
      ctx.starts = []; for (let i = 1; i < rows.length; i++) if (rows[i].q_set > 0 && !(rows[i - 1].q_set > 0)) ctx.starts.push(isoS(rows[i].start));
      const prices = rows.map((r) => num(r.price)).filter((v) => v != null).sort((a, b) => a - b);
      const lo = prices[Math.floor(prices.length / 3)], hi = prices[Math.floor(prices.length * 2 / 3)];
      ctx.priceBand = resample(planPts((r) => r.price == null || !(hi > lo) ? null : r.price <= lo ? -1 : r.price >= hi ? 1 : 0), grid, step, planEnd);   // flat (fixed tariff): none
      ctx.moves = this.freqMoves();
      return ctx;
    }
    // the tariff (plan/tariff.py, panel_data "tariff"): dynamic reads the price sensor; fixed and two-rate are priced here
    tariffKind() { return (this.ws.tariff && this.ws.tariff.kind) || 'dynamic'; }
    tariffPrice(t) {                                 // all-in €/kWh at unix time t; null with a dynamic tariff
      const tr = this.ws.tariff; if (!tr || tr.kind === 'dynamic' || tr.price == null) return null;
      if (tr.kind === 'fixed') return tr.price;
      const lt = t + tzOffset(t), day = Math.floor(lt / D), wd = (day + 3) % 7, m = (lt - day * D) / 60;   // wd: 0 = Monday
      if (tr.weekend && wd >= 5) return tr.offpeak;
      if ((tr.holidays || []).includes(new Date(day * D * 1000).toISOString().slice(0, 10))) return tr.offpeak;
      for (const [a, b] of tr.windows || []) if (a < b ? (m >= a && m < b) : (m >= a || m < b)) return tr.offpeak;
      return tr.price;
    }
    priceAllIn() {
      const incl = this.setting('price_incl', 'switch') === true;
      const n = (k, d) => { const v = num(this.setting(k, 'number')); return v == null ? d : v; };   // setup settings: no entity since step 8
      const mk = n('markup', 0), tx = n('energy_tax', 0), vat = n('vat', 0);
      return (v) => incl ? v : (v + mk + tx) * (1 + vat / 100);
    }
    freqMoves() {
      const mv = this.attr('water_target').recent_moves || [], n = nowS(), out = [];
      for (const x of mv) {
        if (!x.start) continue;
        const [hh, mm, ss] = String(x.start).split(':').map(Number);
        let t = isoS(tf(n, 'ymd') + 'T' + String(hh).padStart(2, '0') + ':' + String(mm).padStart(2, '0') + ':' + String(ss || 0).padStart(2, '0') + 'Z');
        if (t == null) continue; t -= tzOffset(n); if (t > n) t -= D;
        out.push({ t0: t, t1: t + Math.max(60, x.seconds || 60), from: x.from_hz, to: x.to_hz, wanted: x.wanted_hz, dir: x.dir });
      }
      return out;
    }

    // the heat pump's electricity now, kW: the sensor itself, or for a kWh meter the rate HeishaOpt works out (#92)
    elecKw() {
      const e = this.st(this.S('elec_power')), v = this.sv(this.S('elec_power')), u = ((e || {}).attributes || {}).unit_of_measurement;
      return v == null ? null : isEnergy(u) ? num(this.attr('cop_now').electricity_kw) : v * convFactor(u, 'kW');
    }

    // ---- status block, banners
    renderStatus() {
      // chips: an MDI icon (HA's <ha-icon>), the value, the full name as tooltip; the colour follows the state
      // (on: accent, warn: amber, bad: red when stale or an error); a click opens the entity
      const p = this, chips = [], n = nowS();
      const mk = (icon, text, eid, cls, title) => h('span', { class: 'chip ' + (cls || ''), title: title || '', onclick: () => p.moreInfo(eid) }, h('ha-icon', { icon }), text);
      const fz = this.sv(this.S('compressor_freq')), el = this.elecKw();
      chips.push(mk('mdi:sine-wave', fz > 0 ? Math.round(fz) + ' Hz' : T('Off'), this.S('compressor_freq'), fz > 0 ? 'on' : '', T('Compressor frequency') + (fz > 0 ? '' : T(': off'))));
      if (el != null) chips.push(mk('mdi:flash', fx(el, 2) + ' kW', this.S('elec_power'), '', 'Electricity (heat pump)'));
      const hRaw = this.resolve('S:heat_power') !== this.E('heat_power') ? this.sv(this.resolve('S:heat_power')) : null;
      chips.push(mk('mdi:fire', fx(this.sv(this.E('heat_power')), 2) + ' kW', this.E('heat_power'), '', T('Heat power (house + hot water, corrected: corrected flow × corrected ΔT)') + (hRaw != null ? T(' · raw HeishaMon ') + fx(hRaw, 1) + ' kW' : '')));
      const cop = this.sv(this.E('cop_now')); chips.push(mk('mdi:gauge', 'COP ' + (cop == null ? '–' : fx(cop, 1)), this.E('cop_now'), '', 'COP now (measured, 15 min: corrected heat ÷ electricity)'));
      chips.push(mk('mdi:radiator', fx(this.sv(this.E('radiator_heat')), 1) + ' kW', this.E('radiator_heat'), '', 'Emitter heat (what the radiators, underfloor heating or fancoils give the house now, from the corrected water temperatures)'));
      const fl = this.waterCorr() != null ? this.E('corrected_flow_temperature') : this.S('outlet'), flRaw = this.sv(this.S('outlet'));
      chips.push(mk('mdi:waves-arrow-right', fx(this.sv(fl), 1) + ' °C', fl, '', this.waterLabel('Flow temperature') + (fl !== this.S('outlet') && flRaw != null ? T(' · raw HeishaMon ') + fx(flRaw, 1) + ' °C' : '')));
      const rt = this.waterCorr() != null ? this.E('corrected_return_temperature') : this.S('inlet'), rtRaw = this.sv(this.S('inlet'));
      if (this.sv(rt) != null) chips.push(mk('mdi:waves-arrow-left', fx(this.sv(rt), 1) + ' °C', rt, '', this.waterLabel('Return temperature') + (rt !== this.S('inlet') && rtRaw != null ? T(' · raw HeishaMon ') + fx(rtRaw, 1) + ' °C' : '')));
      const lp = this.st(this.E('corrected_flow_rate')) ? this.E('corrected_flow_rate') : this.S('pump_flow'), lpRaw = this.sv(this.S('pump_flow'));
      if (this.sv(lp) != null) chips.push(mk('mdi:pump', fx(this.sv(lp), 1) + ' l/min', lp, '', (lp !== this.S('pump_flow') ? T('Pump flow (corrected for the flow sensor\'s zero)') + (lpRaw != null ? T(' · raw HeishaMon ') + fx(lpRaw, 1) + ' l/min' : '') : T('Pump flow (raw HeishaMon)'))));
      const est = num(this.attr('comfort_target').room_estimate);
      chips.push(mk('mdi:home-thermometer', fx(this.sv(this.S('room')), 1) + ' °C', this.S('room'), '', T('Room temperature (measured)') + (est != null ? T(' · HeishaOpt estimate ') + fx(est, 2) + ' °C' : '')));
      const hpOut = this.sv(this.S('outdoor_hp')), hpTip = hpOut != null ? T(' · heat pump outdoor sensor (raw HeishaMon) ') + fx(hpOut, 1) + ' °C' : '';
      if (this.airOn()) {
        const a = (this.st(this.E('outdoor_air')) || {}).attributes || {};
        chips.push(mk('mdi:thermometer', fx(this.sv(this.E('outdoor_air')), 1) + ' °C', this.E('outdoor_air'), '', T('Outdoor air at the unit (corrected: ') + (a.base || T('Open-Meteo')) + ' ' + fx(a.base_c, 1) + ' °C ' + (num(a.offset_k) < 0 ? '− ' : '+ ') + fx(Math.abs(num(a.offset_k) || 0), 1) + T(' K local shift)') + hpTip));
      }
      const valve = this.st(this.S('three_way_valve')), dfr = this.st(this.S('defrost'));
      if (valve && /^(tank|dhw|hot.?water|on|1|true)$/i.test(valve.state)) chips.push(mk('mdi:water-boiler', 'Hot water', this.S('three_way_valve'), 'on', 'Heating the hot-water tank now'));
      if (dfr && /^(on|1|true|defrost.*)$/i.test(dfr.state)) chips.push(mk('mdi:snowflake-melt', 'Defrost', this.S('defrost'), 'on', 'Defrosting the outdoor coil now'));
      const pl = this.sv(this.Ed('power_limit', 'number')), plp = this.sv(this.Ed('power_limit_plan', 'number')), wt = this.attr('water_target').power_limit || {};
      if (pl > 0) {
        let t = T('Live ≤ ') + fx(pl / 1000, 2) + ' kW'; const hz = this.sv(this.E('power_limit_hz'));
        if (plp > 0 && plp < pl) t += T(' (plan lower)'); else if (wt.off) t += T(' · off'); else if (hz != null) t += ' · ≤ ' + Math.round(hz) + ' Hz';
        chips.push(mk('mdi:transmission-tower', t, this.Ed('power_limit', 'number'), wt.capped ? 'bad' : 'warn', T('Power limit now') + (wt.capped ? T(': limiting the compressor') : '')));
      }
      if (plp > 0) {
        const nb = (this.attr('plan_heat').plan || []).filter((x) => x.q_limit != null && x.q_set >= x.q_limit - 0.05).length;
        chips.push(mk('mdi:transmission-tower-export', T('Plan ≤ ') + fx(plp / 1000, 2) + ' kW' + (nb ? T(' · binds ') + fx(nb / 4, 1) + ' h' : T(' · not binding')), this.Ed('power_limit_plan', 'number'), nb ? 'warn' : '', 'Power limit for the plan'));
      }
      const bo = this.st(this.E('second_heat_source'));
      if (bo && bo.state === 'on' && this.setting('hybrid', 'switch') === true) { const ba = bo.attributes || {}; chips.push(mk(SRC.icon, SRC.name + (ba.heat_kw != null ? ' ' + fx(ba.heat_kw, 1) + ' kW' : ''), this.E('second_heat_source'), 'on', SRC.name + T(': heat planned for this interval'))); }
      const hs = this.st(this.S('room_heater_set'));
      if (hs && hs.state === 'free') { const on = (this.st(this.S('heater_on')) || {}).state === 'on'; chips.push(mk('mdi:heating-coil', T('Heater ') + (on ? 'on' : 'free'), this.S('heater_on'), on ? 'bad' : 'warn', T('Backup heater: ') + (on ? T('on now') : T('free to switch on')))); }
      const pc = ((this.attr('activity') || {}).pump_calibration || {}).progress;
      if (pc) {   // the pump calibration holds the compressor off: its progress and the minutes left
        const left = T('@1 min').split('@1').join(String(Math.max(1, Math.ceil(pc.minutes_left || 0))));
        chips.push(mk('mdi:pump', (pc.phase === 'stopping' ? T('Pump calibration: stopping the compressor') : T('Pump calibration') + ' ' + pc.point + '/' + pc.of) + ' · ' + left,
          this.E('activity'), 'on', T('The compressor stays off until the pump calibration is done')));
      }
      const fa = isoS(this.attr('fit_status').fitted_at), pa = isoS(this.attr('plan_heat').generated_at), when = (t) => tf(t, 'ymd') === tf(n, 'ymd') ? tf(t, 'hm') : tf(t, 'dhm');
      const fitOld = !(fa && n - fa < 8 * D), planOld = !(pa && n - pa < 1800);
      chips.push(mk('mdi:chart-bell-curve', T('Fit ') + (fa ? when(fa) : '–'), this.E('fit_status'), fitOld ? 'bad' : '', T('Last House model fit') + (fitOld ? T(': more than 8 days ago (red)') : '')));
      chips.push(mk('mdi:calendar-clock', T('Plan ') + (pa ? when(pa) : '–'), this.E('plan_status'), planOld ? 'bad' : '', T('Last plan') + (planOld ? T(': older than 30 minutes (red)') : '')));
      // Sensor health and Steering lead the one chip row (below the title, above the tabs); the Mode stays in the bar
      const b = (key, icon, name, bad) => { const eid = this.E(key), s = this.st(eid), v = s && (key === 'health' ? healthT(s.state) : s.state); return s ? mk(icon, v, eid, bad(s.state) ? 'bad' : '', T(name) + ': ' + v) : null; };
      const lead = [b('health', 'mdi:heart-pulse', 'Sensor health', (v) => v !== 'ok'), b('steering', 'mdi:steering', 'Steering', (v) => v === 'paused' || /direct mode|room thermostat/.test(v || ''))].filter(Boolean);
      const sp = this.st(this.E('steering'));
      if (sp && sp.state === 'paused' && lead.length) {
        lead[lead.length - 1].title = pauseWhy(sp.attributes || {}, this.setting('override_pause_min'));
        // the minutes to the automatic resume (the last paused item's end: then everything is steered again)
        const ends = Object.values((sp.attributes || {}).paused_until || {}).map(isoS).filter((x) => x != null);
        if (ends.length) { const left = Math.max(1, Math.ceil((Math.max(...ends) - nowS()) / 60)), tn = lead[lead.length - 1].lastChild;
          if (tn && tn.nodeType === 3) tn.textContent = tn.textContent + ' · ' + T('@1 min').split('@1').join(String(left)); }
        // #60: end the pause at once (button.resume_steering); HA's toast says why when it is refused
        lead.push(h('span', { class: 'chip warn', title: T('End the pause now: HeishaOpt steers with the plan again'),
          onclick: () => this._hass.callService('button', 'press', { entity_id: this.Ed('resume_steering', 'button') }).catch((err) => this.toast(err && err.message || String(err))) },
          h('ha-icon', { icon: 'mdi:play-circle-outline' }), T('Resume steering')));
      }
      swap(this.$status, h('div', { class: 'chips' }, lead, chips));
      const ms = this.st(this.Ed('mode', 'select'));
      if (ms && !this.$mode) {
        this.$modeSel = h('select', { class: 'mode', title: 'Mode: off, shadow (advice only) or on (steers the heat pump)',
          onchange: (e) => {
            if (!this.confirmMode(e.target.value)) { e.target.value = (this.st(this.Ed('mode', 'select')) || {}).state; return; }
            this._hass.callService('select', 'select_option', { entity_id: this.Ed('mode', 'select'), option: e.target.value });
          } });
        this.$mode = h('span', { class: 'chip modechip', title: 'Mode' }, h('ha-icon', { icon: 'mdi:heat-pump' }), this.$modeSel);
      }
      if (ms && this.shadowRoot.activeElement !== this.$modeSel) {
        swap(this.$modeSel, (ms.attributes.options || []).map((o) => h('option', { value: o, selected: o === ms.state }, o)));
        this.$mode.className = 'chip modechip ' + (ms.state === 'on' ? 'on' : ms.state === 'off' ? 'warn' : '');
      }
      swap(this.$badges, ms ? this.$mode : null);
      this.renderBanners();
    }
    // Mode on for a Steerable Model not yet tried on a user's own unit (support.untested, heatpump/frequency_report.py):
    // ask first. A select entity cannot ask, so the backend raises a repair issue as well; confirming that one ends both.
    confirmMode(v) {
      const s = this.ws.support;
      if (v === 'on' && s && s.risk_open && !window.confirm(T('With a PanaProxy there is no safety net: if Home Assistant or HeishaOpt stops, the heat pump keeps its last water target, and if it was off, it stays off. Your house can get cold. You run it this way at your own risk.\n\nSwitch to on? HeishaOpt starts steering only after you confirm the notice under Settings → System → Repairs.'))) return false;
      if (v !== 'on' || !s || !s.untested) return true;
      if (s.link === 'panaproxy') return window.confirm(T('HeishaOpt has not steered ') + (s.model ? 'WH-' + s.model : T('this Model')) + T(' on a real install yet. Its frequency limits are verified, ') + T('but no user has run it in mode on so far.\n\nSwitch to on? Then watch the room and the Steering log closely the first days.'));
      return window.confirm(T('HeishaOpt has not steered ') + (s.model ? 'WH-' + s.model : T('this Model')) + T(' on a real install yet. Its frequency limits are verified, ')
        + T('but no user has run it in mode on so far.\n\nSwitch to on? Then install HeishaOpt\'s HeishaMon fallback rules (Settings → Advanced → HeishaMon) and watch the room and the Steering log closely the first days.'));
    }
    renderBanners() {
      const out = [];
      // the backend's notices (ha/panel.py notices): the first days' notice can be hidden in this browser for 3 days
      for (const x of this.ws.notices || []) {
        if (x.id && LS.get('noticeHide.' + x.id, 0) > Date.now()) continue;
        out.push([x.level || 'warning', x.text || String(x), x.icon, x.id]);
      }
      if (this.ws.error) out.push(['error', T('HeishaOpt did not answer the panel (') + this.ws.error + T('). Is the integration loaded?')]);
      // heat-pump errors (sensor.wpo_heat_pump_error, heatpump/errors.py): a new code shows for 24 h with its meaning from the
      // Series' service manual, first and last seen
      const er = this.st(this.E('heat_pump_error'));
      if (er) {
        const a = er.attributes || {}, first = isoS(a.first_seen), last = isoS(a.last_seen), active = er.state && !['ok', 'none', 'no error', 'unknown', 'unavailable', 'off', 'H00'].includes(er.state);
        if (active) out.push(['error', T('**Heat pump error ') + (a.code || er.state) + '**' + (a.meaning ? ': ' + a.meaning : '') + (first ? T(' · first seen ') + tf(first, 'dmhm') + ' (' + ago(first) + ')' : '') + (last ? T(', last seen ') + ago(last) : '') + (a.reported && a.reported !== a.code ? T(' · HeishaMon now reports ') + a.reported : '') + (a.source ? T('. *Source: ') + a.source + '*' : ''), 'mdi:alert-circle']);
      }
      const hl = this.st(this.E('health'));
      // the electricity sensor at 0 W while the compressor runs (heatpump/elec_check.py): e.g. HeishaMon's own estimate
      const ec = this.ws.elec_check;
      if (ec && ec.flagged) out.push(['warning', T('**Your electricity sensor reads 0 W while the compressor runs**') + ' (' + ec.zero_min + T(' of ') + ec.running_min + T(' running minutes in the last 6 hours). ')
        + T('HeishaMon\'s own consumption (Heat Power Consumed) is Panasonic\'s estimate in 200 W steps and reads 0 W at low load, so the COP, the costs and the Model report come out wrong. Choose an S0 or kWh meter as the electricity sensor: Settings → Devices & services → HeishaOpt → Reconfigure.'), 'mdi:flash-alert']);
      if (hl && hl.state !== 'ok') {
        // why: the reduced functions and, by name, the sources that are unavailable (often the only reason, e.g. a sensor
        // that dropped out once; coordinator.health)
        const why = (hl.attributes.reduced || []).map(msgT), un = Object.keys(hl.attributes.unavailable_since || {});
        if (un.length) why.push(T('unavailable: ') + un.map((k) => { const e = this.S(k), s = e && this.st(e); return (s && s.attributes && s.attributes.friendly_name) || e || k; }).join(', '));
        out.push(['warning', T('Sensor health: ') + healthT(hl.state) + (why.length ? ' — ' + why.join('; ') : ''), 'mdi:heart-pulse']);
      }
      const hideNotice = (id) => { LS.set('noticeHide.' + id, Date.now() + 3 * 86400000); this.renderBanners(); };
      const boxes = out.map(([lvl, t, icon, id]) => h('div', { class: 'banner ' + lvl + (id ? ' notice-' + id : '') }, h('ha-icon', { icon: icon || (lvl === 'error' ? 'mdi:alert-circle' : 'mdi:alert') }), h('span', { html: md(t) }),
        id ? h('button', { class: 'chipbtn', style: 'margin-left:auto', title: 'Hide this notice in this browser for 3 days', onclick: () => hideNotice(id) }, 'Hide') : null));
      const sup = this.supportBox();
      swap(this.$banner, sup, boxes);
    }
    // A Model without a fitted model (not in the catalogue) is not supported: no plan, no steering; a Supported Model whose
    // frequency limits are not verified runs in shadow mode (ADR-0011). The panel asks for the unit's frequency data
    // (a prefilled GitHub issue the user submits; heatpump/frequency_report.py).
    supportBox() {
      const s = this.ws.support;
      if (!s || s.state === 'steerable' || (LS.get('supportHideUntil', 0) > Date.now())) return null;
      const model = s.model ? 'WH-' + s.model : (s.units && s.units.length ? s.units.join(' / ') : T('your heat pump'));
      // no Model recognised (#16: a supported 5H whose HeishaMon model sensor gave nothing was told it was not supported):
      // say why and how to choose the Model by hand; the Model may well be supported
      const why = { no_sensor: T('HeishaMon\'s model sensor is not in the setup.'), no_state: T('HeishaMon\'s model sensor reports nothing (an older HeishaMon firmware, or the sensor is disabled).'),
        not_recognised: T('HeishaMon reports ') + '"' + (s.top92 || '') + '"' + T(', which is not one of the supported Models.') }[s.model_status];
      const unknown = s.state !== 'supported' && !s.model && why;
      const t = unknown
        ? T('**HeishaOpt does not know which heat pump you have.** ') + why + T(' Until it knows, it makes no plan. If your Model is in the list of [supported Models](https://heronimonimo.github.io/HeishaOpt/supported-models/), choose it by hand: Settings → Devices & services → HeishaOpt → Reconfigure → *Model*.\n\n')
          + T('Not in the list? Your Home Assistant history probably holds its frequency limits. **Share heat pump data** prepares a GitHub issue with only the lowest and highest hourly frequency per 1 °C of your unit\'s own outdoor reading and how many hours each value rests on: no location, names or time series. Add your Model in its Notes, as HeishaOpt could not read it. You review it and submit it yourself on GitHub; nothing is sent automatically.')
        : (s.state === 'supported'
        ? T('**HeishaOpt does not steer ') + model + T(' yet.** It plans for this Model and shows what it would send (shadow mode), but its minimum and maximum compressor frequency are not verified yet, so it does not write to the heat pump.\n\n')
        : T('**HeishaOpt does not support ') + model + T(' yet.** It has no fitted model for this Model, so it makes no plan and does not steer. A Model is supported once there is public data about it (Heat Pump KEYMARK points, Panasonic tables) and its compressor frequency limits are known.\n\n')) +
        T('Your Home Assistant history probably holds the frequency limits. **Share heat pump data** prepares a GitHub issue with only the lowest and highest hourly frequency per 1 °C of your unit\'s own outdoor reading, how many hours each value rests on, how far the fitted model is off for your unit (if there is one), your Model as HeishaMon reports it and the HeishaOpt version: no location, names or time series. You review it and submit it yourself on GitHub; nothing is sent automatically. Once enough reports agree, steering is enabled for your Model in an update.');   // through T: it stayed English in the Dutch and German panel (18 Dec 2026)
      const status = freqStatus(s);
      const hide = (days) => { LS.set('supportHideUntil', Date.now() + days * 86400000); this.renderBanners(); };
      const btns = [];
      // the box shows only for a Model that is not supported; the link exists once the history holds enough whole
      // running hours (support_panel: url None below min_hours, or while the sensors are missing or the read failed)
      if (s.url) btns.push(h('a', { class: 'chipbtn', href: s.url, target: '_blank', rel: 'noopener', title: 'Opens a prefilled GitHub issue; you review and submit it yourself', onclick: () => setTimeout(() => hide(90), 500) }, 'Share heat pump data'));
      if (s.url && s.text) btns.push(freqCopy(this, () => this.ws.support, null));
      btns.push(h('button', { class: 'chipbtn', onclick: () => hide(30) }, 'Not now'));
      return h('div', { class: 'banner info support' }, h('ha-icon', { icon: 'mdi:sine-wave' }),
        h('div', {}, h('span', { html: md(t) }), status ? h('div', { class: 'note', html: md(status) }) : null,
          s.url ? h('div', { class: 'note', html: md(T(FREQ_APP_NOTE)) }) : null,
          h('div', { class: 'chips', style: 'margin-top:8px' }, ...btns)));
    }

    // ---- the (i) tooltip: hover on a desktop, a tap pins it (a phone), focus and Enter from the keyboard; Escape, a tap
    // elsewhere or a scroll closes it. content: markdown text ({src} replaced) or a function giving HTML, read when opened.
    // One shared box (this.$tip, role tooltip) is placed next to the icon, inside the window.
    tip(content, label = 'More information') {
      const el = h('span', { class: 'tip', role: 'button', tabindex: '0', 'aria-label': label, 'aria-expanded': 'false' }, 'i');
      el._tip = content;
      const toggle = (e) => { e.preventDefault(); e.stopPropagation(); if (this._tipAt === el && this._tipPinned) this.tipClose(); else this.tipOpen(el, true); };
      el.addEventListener('mouseenter', () => { if (!this._tipPinned) this.tipOpen(el, false); });
      el.addEventListener('mouseleave', () => { if (this._tipAt === el && !this._tipPinned) this.tipClose(); });
      el.addEventListener('focus', () => { if (this._tipAt !== el) this.tipOpen(el, false); });
      el.addEventListener('blur', () => { if (this._tipAt === el && !this._tipPinned) this.tipClose(); });
      el.addEventListener('click', toggle);
      el.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') toggle(e); });
      return el;
    }
    tipOpen(el, pin) {
      if (this._tipAt && this._tipAt !== el) this.tipClose();
      const box = this.$tip; if (!box) return;
      let html = ''; try { html = typeof el._tip === 'function' ? el._tip() || '' : md(L(el._tip)); } catch (e) { html = ''; }
      box.innerHTML = html; this._tipAt = el; this._tipPinned = !!pin;
      el.setAttribute('aria-expanded', 'true'); el.setAttribute('aria-describedby', 'wpo-tip');
      box.classList.add('open'); this._tipTop = el.getBoundingClientRect().top; this.tipPlace();
    }
    // a scroll closes the tooltip only when its icon really moved: a redraw that changes the height of something above
    // it scrolls the page too (the browser keeps what you read in place), and that closed it after a few seconds (#120)
    tipScroll() {
      const el = this._tipAt; if (!el) return;
      if (!el.isConnected || Math.abs(el.getBoundingClientRect().top - this._tipTop) > 40) this.tipClose(); else this.tipPlace();
    }
    tipPlace() {
      const el = this._tipAt, box = this.$tip, r = el.getBoundingClientRect(), vw = window.innerWidth || 800, vh = window.innerHeight || 600, w = box.offsetWidth, bh = box.offsetHeight;
      box.style.left = clamp(r.left + r.width / 2 - w / 2, 8, Math.max(8, vw - w - 8)) + 'px';
      box.style.top = (r.bottom + 6 + bh > vh - 8 && r.top - 6 - bh >= 8 ? r.top - 6 - bh : r.bottom + 6) + 'px';
    }
    tipClose() {
      if (this._tipAt) { this._tipAt.setAttribute('aria-expanded', 'false'); this._tipAt.removeAttribute('aria-describedby'); }
      this._tipAt = null; this._tipPinned = false; if (this.$tip) this.$tip.classList.remove('open');
    }
    // ---- blocks: a graph card has its explanation behind the (i) in its title row
    chartCard(id, opts = {}) {
      const spec = CHARTS[id]; let c = this.charts.get(id);
      if (!c) { c = new TimeChart(this, id, spec); this.charts.set(id, c); }
      const t = h('span', {}, L(spec.title)); if (spec.title.includes('{src}')) this.blocks.push({ update: () => { t.textContent = L(spec.title); } });
      const note = opts.note || spec.note;
      return h('div', { class: 'card' }, h('h2', {}, t, note ? this.tip(note, 'About this graph') : null, opts.badge || null), c.el);
    }
    xyCard(spec) {
      const c = new XYChart(this, spec); (this.xy = this.xy || []).push(c);
      const note = spec.tipExtra ? () => md(spec.note || '') + (spec.tipExtra(this) || '') : spec.note;
      return h('div', { class: 'card' }, h('h2', {}, spec.title, note ? this.tip(note, 'About this graph') : null), c.el);
    }
    async refreshXY() {
      if (!window.uPlot) return;
      for (const c of this.xy || []) {
        if (!c.el.isConnected || !c.el.closest('.page') || c.el.closest('.page').classList.contains('hide')) continue;
        if (c.el.closest('details') && !c.el.closest('details').open) continue;
        if (c.builtFor === this._fitAt + this._planAt + this.themeKey && c.u) continue;
        c.builtFor = this._fitAt + this._planAt + this.themeKey;
        try { await c.build(); } catch (e) { console.error('HeishaOpt graph', c.spec.title, e); }
      }
    }
    text(fn, cls = 'text') { const el = h('div', { class: cls }); const b = { el, html: null, update: () => { let v; try { v = fn() || ''; } catch (e) { v = ''; } if (v !== b.html) { b.html = v; el.innerHTML = v; } } };   /* only a change (#35, as swap) */ this.blocks.push(b); b.update(); return el; }
    tiles(list) {
      const el = h('div', { class: 'tiles' });
      const b = { update: () => { if (this._tipAt && el.contains(this._tipAt)) return;
        swap(el, list.filter((t) => !t.when || t.when()).map((t) => { const v = t.value(); return h('div', { class: 'tile', onclick: () => this.moreInfo(t.eid && t.eid()) }, h('ha-icon', { icon: t.icon || 'mdi:information-outline' }), h('div', { style: 'min-width:0' }, h('div', { class: 'v' }, v), h('div', { class: 'l' }, typeof t.label === 'function' ? t.label() : t.label, t.tip ? this.tip(t.tip) : null))); })); } };
      this.blocks.push(b); b.update(); return el;
    }
    // settings rows: inline controls (number, switch, select, time, button); the name opens the entity's own dialog
    settings(title, rows, opts = {}) {
      const el = h('div', { class: 'settings' }), self = this;
      const head = title ? h('h3', {}, L(title)) : null;
      const b = { update() {
        if (head) head.textContent = L(title);
        if (el.contains(self.shadowRoot.activeElement) || (self._tipAt && el.contains(self._tipAt))) return;      // do not disturb typing or an open tooltip
        swap(el, rows.map((r) => {
          if (r.when && !r.when(self)) return null;
          if (r.section) return h('div', { class: 'ssec' }, L(r.section));
          const eid = self.Ed(r.key, r.dom), s = self.liveSt(r.key, r.dom);
          if (!s) {                                 // an advanced / learned setting (no entity): edited through the panel
            const v = (self.ws.settings || {})[r.key], m = (self.ws.setting_meta || {})[r.key];
            if (m && m.place === 'setup') {         // set during setup: read-only here (Reconfigure)
              if (v === undefined || v === null) return null;
              const txt = v === true ? 'on' : v === false ? 'off' : r.key === 'hybrid_source' && SRC_KINDS[v] ? SRC_KINDS[v][0] : r.key === 'price_source' && v === 'market' ? 'EpexPredictor' : String(v);
              return h('div', { class: 'srow', title: 'Set during setup (Reconfigure)' }, h('span', { class: 'sname' }, L(r.name), r.tip ? self.tip(r.tip) : null), h('span', { class: 'ro' }, txt), h('span', { class: 'unit' }, r.unit || m.unit || ''));
            }
            if (!m) {
              if (v === undefined || v === null) return null;
              const txt = v === true ? 'on' : v === false ? 'off' : String(v);
              return h('div', { class: 'srow' }, h('span', { class: 'sname' }, L(r.name), r.tip ? self.tip(r.tip) : null), h('span', { class: 'ro' }, txt), h('span', { class: 'unit' }, CU(r.unit || '')));
            }
            return h('div', { class: 'srow' }, h('span', { class: 'sname', title: m.place === 'learned' ? T('Set at once; the next fit replaces it (with Apply a fit automatically on)') : T('Saving reloads HeishaOpt (a few seconds)') }, L(r.name), r.tip ? self.tip(r.tip) : null),
              self.optCtl(r.key, m, v), h('span', { class: 'unit' }, r.unit || m.unit || ''));
          }
          const a = s.attributes || {}, call = (dom, svc, data) => self._hass.callService(dom, svc, Object.assign({ entity_id: eid }, data));
          let ctl;
          if (r.dom === 'number' || r.dom === 'input_number') {
            ctl = h('input', { type: 'number', value: s.state, min: a.min, max: a.max, step: a.step || 'any', onchange: (e) => call(r.dom, 'set_value', { value: Number(e.target.value) }) });
          } else if (r.dom === 'switch') {
            // a refused switch (e.g. the alternative-sensor boost without a defrost guard): back, and HA's toast says why
            ctl = h('input', { type: 'checkbox', checked: s.state === 'on', onchange: (e) => call('switch', e.target.checked ? 'turn_on' : 'turn_off', {}).catch((err) => { e.target.checked = s.state === 'on'; self.toast(err && err.message || String(err)); }) });
          } else if (r.dom === 'select') {
            ctl = h('select', { onchange: (e) => { if (r.key === 'mode' && !self.confirmMode(e.target.value)) { e.target.value = s.state; return; } call('select', 'select_option', { option: e.target.value }); } }, (a.options || []).map((o) => h('option', { value: o, selected: o === s.state }, optLabel(r.key, o))));
          } else if (r.dom === 'time') {
            ctl = h('input', { type: 'time', value: String(s.state).slice(0, 5), onchange: (e) => call('time', 'set_value', { time: e.target.value + ':00' }) });
          } else if (r.dom === 'button') {
            // a press that changes the heat pump asks first (r.confirm); a refused press: HA's message in a toast
            ctl = h('button', { class: 'chipbtn', onclick: () => { if (r.confirm && !window.confirm(T(r.confirm))) return;
              call('button', 'press', {}).catch((err) => self.toast(err && err.message || String(err))); } }, 'Press');
          } else ctl = h('span', {}, s.state);
          return h('div', { class: 'srow' }, h('span', { class: 'sname', onclick: () => self.moreInfo(eid) }, L(r.name), r.tip ? self.tip(r.tip) : null, r.info ? h('span', { class: 'sinfo' }, r.info(self)) : null), ctl, h('span', { class: 'unit' }, a.unit_of_measurement || ''));
        }).filter(Boolean));
      } };
      this.blocks.push(b); b.update();
      return h('div', {}, head, el);
    }
    // ---- the Settings tab's editors (ha/panel_settings.py): every setting except the setup's (Reconfigure)
    async setOpt(type, data, label) {
      const place = type === 'set_setting' ? ((this.ws.setting_meta || {})[data.key] || {}).place : 'options';
      try { await this._hass.callWS(Object.assign({ type: 'wp_optimizer/' + type }, data)); }
      catch (e) { this.toast(T('Not saved: ') + msgT(errText(e))); for (const b of this.blocks) b.update(); return; }
      if (place === 'learned') {                          // no reload: a learned value is set at once
        this.toast(label || T('Saved'));
        clearTimeout(this._optT); this._optT = setTimeout(() => this.fetchPanelData().then(() => { for (const b of this.blocks) b.update(); }), 3000);
        return;
      }
      if (type === 'set_setting' && this.ws.settings) this.ws.settings[data.key] = data.value;   // saved: shown until the reload too
      this.reloading();
    }
    // an options change reloads HeishaOpt, once, about 10 s after the last change (ha/reload_soon.py): said while it
    // waits, then "reloading…" until panel_data answers again (after it failed once, or 5 s) and everything is redrawn
    reloading() {
      let t0 = Date.now(), failed = false; const id = (this._reloadId || 0) + 1;
      this._reloadId = id; this.$reload.textContent = T('Saved: HeishaOpt reloads in a few seconds, once for all your changes'); this.$reload.classList.remove('hide');
      const poll = async () => {
        if (this._reloadId !== id) return;
        let ok = false, wait = false;
        try { const d = await this._hass.callWS({ type: 'wp_optimizer/panel_data' }); ok = !!d; wait = !!(d && d.reload_pending); } catch (e) { failed = true; }
        if (this._reloadId !== id) return;
        if (wait) { t0 = Date.now(); setTimeout(poll, 1500); return; }
        this.$reload.textContent = T('Saved: HeishaOpt is reloading…');
        if (ok && (failed || Date.now() - t0 > 5000)) {
          await this.fetchPanelData(); this.$reload.classList.add('hide'); this._onHass(true); for (const b of this.blocks) b.update();
          return;
        }
        if (Date.now() - t0 > 90000) { this.$reload.textContent = T('HeishaOpt did not come back after the change: reload this page, or see the log.'); return; }
        setTimeout(poll, 1500);
      };
      setTimeout(poll, 1500);
    }
    optCtl(key, m, v) {
      const set = (value) => this.setOpt('set_setting', { key, value });
      if (m.dom === 'number') return h('input', { type: 'number', value: v == null ? '' : v, min: m.min, max: m.max, step: m.step || 'any', onchange: (e) => { if (e.target.value !== '') set(Number(e.target.value)); } });
      if (m.dom === 'switch') return h('input', { type: 'checkbox', checked: v === true, onchange: (e) => set(e.target.checked) });
      if (m.dom === 'select') return h('select', { onchange: (e) => set(e.target.value) }, (m.options || []).map((o) => h('option', { value: o, selected: o === v }, optLabel(key, o))));
      if (m.dom === 'time') return h('input', { type: 'time', value: v ? String(v).slice(0, 5) : '', onchange: (e) => { if (e.target.value) set(e.target.value); } });
      return h('span', {}, String(v));
    }
    // an entity field: free text with the matching entities as suggestions (works without HA's own pickers)
    entityInput(domains, value, placeholder, onSet) {
      const id = 'dl' + Math.random().toString(36).slice(2);
      const ids = Object.keys(this._hass.states || {}).filter((e) => !domains || !domains.length || domains.includes(e.split('.')[0])).sort();
      const inp = h('input', { type: 'text', value: value || '', placeholder: placeholder || '', list: id, style: 'min-width:0;width:100%', onchange: (e) => onSet(e.target.value.trim() || null) });
      return h('span', { style: 'flex:2;min-width:0' }, inp, h('datalist', { id }, ids.map((e) => h('option', { value: e }, (this._hass.states[e].attributes || {}).friendly_name || ''))));
    }
    // the sources (entity mappings), the HeishaMon device and address: set during setup, shown read-only
    sourcesView() {
      const el = h('div', { class: 'settings' }), self = this;
      const row = (name, txt, title) => h('div', { class: 'srow' }, h('span', { class: 'sname', title: title || '' }, name), h('span', { class: 'ro' }, txt), h('span', { class: 'unit' }, ''));
      const b = { update() {
        const o = self.ws.options || {}, own = o.sources || {}, used = self.ws.sources || {}, dv = (self._hass.devices || {})[o.device];
        swap(el, row(o.device_label || T('HeishaMon device'), o.device ? (dv && (dv.name_by_user || dv.name)) || o.device : 'auto'),
          row('HeishaMon address', o.host || T('from the HeishaMon device')),
          ...(o.source_info || []).map((si) => row(si.label.replace(/ \(.*$/, '') + (si.required ? ' *' : ''), own[si.key] || (used[si.key] ? 'auto: ' + used[si.key] : 'none'), si.label)),
          ...(o.heat_meter ? [['meter_flow', T('Heat meter: water flow')], ['meter_outlet', T('Heat meter: outlet temperature')], ['meter_inlet', T('Heat meter: inlet temperature')], ['meter_heat', T('Heat meter: heat power')]]
            .map(([k, name]) => row(name, o.heat_meter[k] || 'none')) : []));
      } };
      this.blocks.push(b); b.update();
      return h('div', {}, h('div', { class: 'note' }, 'auto: found automatically. * needed.'), el);
    }
    // the Other heat sources: set during setup, shown read-only
    heatSourcesView() {
      const KIND = { electric: 'electric heater', airco: 'airco', fuel: 'stove / fuel' };
      return this.text(() => { const l = (this.ws.options || {}).heat_sources || [];
        return l.length ? md(l.map((x) => '- **' + (x.name || '–') + '** (' + (KIND[x.kind] || x.kind || '') + T('): on when ') + (x.on_entity || '–') + (x.power_entity ? T(', electricity ') + x.power_entity : '')
          + (x.own_room ? T(', heats only its own room') : '')).join('\n')) : 'none'; }, 'note');
    }
    // HeishaMon's setup and HeishaOpt's rules on HeishaMon (wp_optimizer/heishamon): read first, change only after a confirmation
    heishamonBox() {
      const self = this, out = h('div', { class: 'note' }), btns = h('div', { class: 'chips', style: 'margin-top:6px' });
      const say = (t) => { out.innerHTML = md(t); };
      const call = async (action, extra) => {
        try { return await self._hass.callWS(Object.assign({ type: 'wp_optimizer/heishamon', action }, extra || {})); }
        catch (e) { say('⛔ ' + msgT(errText(e))); return null; }
      };
      const btn = (label, fn) => h('button', { class: 'chipbtn', onclick: fn }, label);
      const reset = () => btns.replaceChildren(btn('Check HeishaMon’s settings', setupCheck), btn('Install HeishaOpt’s rules on HeishaMon…', rulesCheck));
      const setupCheck = async () => {
        say('Reading HeishaMon’s settings…'); const r = await call('setup_check'); reset(); if (!r) return;
        say(T('**HeishaMon at ') + r.host + '**\n' + r.lines.map((l) => '- ' + l).join('\n'));
        if (r.off.length) btns.replaceChildren(btn(T('Turn on: ') + r.off.join(', '), async () => {
          say('Saving HeishaMon’s settings…'); const x = await call('setup_turn_on'); reset(); if (x) say((x.ok ? '✅ ' : '⚠️ ') + x.result); }),
        btn('Cancel', () => { say('Nothing was changed on HeishaMon.'); reset(); }));
      };
      const rulesCheck = async () => {
        say('Reading HeishaMon’s rules…'); const r = await call('rules_check'); reset(); if (!r) return;
        say(msgT(r.what));
        btns.replaceChildren(btn(r.kind === 'other' ? T('Back up and overwrite') : T('Install ') + r.marker, async () => {
          say('Installing…'); const x = await call('rules_install', { overwrite: r.kind === 'other' }); reset();
          if (x) say((x.ok ? T('✅ Installed.') : T('⚠️ Not installed as sent.')) + '\n' + msgLinesT(x.result)); }),
        btn('Cancel', () => { say('Nothing was changed on HeishaMon.'); reset(); }));
      };
      reset();
      return h('div', {}, btns, out);
    }
    listEditor(kind) {                               // the Power limit schedules (the Other heat sources: heatSourcesView)
      const el = h('div', { class: 'settings' }), self = this, sched = kind === 'schedules';
      let rows = null;
      const key = () => (self.ws.options || {})[sched ? 'schedules_key' : 'heat_sources_key'];
      const save = () => self.setOpt('set_list', { key: key(), items: rows.filter((x) => sched ? x.entity_id : x.on_entity) }, 'Saved');
      const draw = () => {
        el.replaceChildren(...rows.map((x, i) => h('div', { class: 'srow', style: 'flex-wrap:wrap' },
          sched ? [self.entityInput(['schedule'], x.entity_id, 'schedule helper', (v) => { x.entity_id = v; }),
            h('input', { type: 'number', min: 0.1, max: 20, step: 0.1, value: x.kw == null ? '' : x.kw, style: 'width:80px', onchange: (e) => { x.kw = Number(e.target.value); } }), h('span', { class: 'unit' }, 'kW')]
            : [h('input', { type: 'text', value: x.name || '', placeholder: 'name', style: 'width:120px', onchange: (e) => { x.name = e.target.value; } }),
              self.entityInput(['switch', 'binary_sensor', 'input_boolean', 'climate', 'sensor'], x.on_entity, 'on when', (v) => { x.on_entity = v; }),
              h('select', { onchange: (e) => { x.kind = e.target.value; } }, [['electric', 'Electric heater'], ['airco', 'Airco'], ['fuel', 'Stove / fuel']].map(([k, l]) => h('option', { value: k, selected: x.kind === k }, l))),
              self.entityInput(['sensor'], x.power_entity, 'its electricity (optional)', (v) => { x.power_entity = v; })],
          h('button', { class: 'chipbtn', title: 'Remove', onclick: () => { rows.splice(i, 1); draw(); } }, '✕'))),
          h('div', { class: 'chips', style: 'margin-top:6px' },
            h('button', { class: 'chipbtn', onclick: () => { rows.push(sched ? { entity_id: '', kw: 2 } : { name: '', on_entity: '', kind: 'electric', power_entity: null }); draw(); } }, 'Add'),
            h('button', { class: 'chipbtn', onclick: save }, 'Save')));
      };
      let shown = null;                              // the saved list drawn; the rows being edited stay until it changes (#35)
      const b = { update() {
        if (el.contains(self.shadowRoot.activeElement)) return;
        const now = JSON.stringify(((self.ws.options || {})[sched ? 'schedules' : 'heat_sources']) || []);
        if (now === shown) return;
        shown = now; rows = JSON.parse(now); draw();
      } };
      this.blocks.push(b); b.update();
      return el;
    }
    toast(message) { this.dispatchEvent(new CustomEvent('hass-notification', { detail: { message, duration: 15000 }, bubbles: true, composed: true })); }
    details(title, kids, open = false, id) {
      const key = 'open.' + (id || title), d = h('details', { class: 'sub', open: LS.get(key, open) }, h('summary', {}, title), ...kids);
      d.addEventListener('toggle', () => { LS.set(key, d.open); if (d.open) { this.refreshCharts(); this.refreshXY(); } });
      return d;
    }

    buildPages() { buildNow(this); buildHp(this); buildCost(this); buildWeather(this); buildLearned(this); buildExplore(this); buildSettings(this); buildContribute(this); }
  }

  function tzOffset(t) {                              // the server time zone's offset from UTC at t (s)
    try { const s = new Date(t * 1000).toLocaleString('en-US', { timeZone: TZ }); return (Date.parse(s + ' UTC') - Math.floor(t) * 1000) / 1000; } catch (e) { return -new Date(t * 1000).getTimezoneOffset() * 60; }
  }
  // the language for this browser: its own choice, else Home Assistant's (nl-NL, de-AT, ... by their first part)
  const haLang = () => { const ha = String(LOC.language || '').toLowerCase().split(/[-_]/)[0]; return LANGS[ha] ? ha : 'en'; };
  const pickLang = () => { const own = LS.get('lang', null); return LANGS[own] ? own : haLang(); };
  async function loadI18n(base, ver) {
    const lang = pickLang(); I18N.lang = lang; I18N.d = null;
    if (lang === 'en') return;
    const pre = window.HeishaOptI18n && window.HeishaOptI18n[lang];       // the docs' demo embeds them
    if (pre) { I18N.d = pre; return; }
    try { const r = await fetch(base + '/i18n/' + lang + '.json?v=' + ver); if (r.ok) I18N.d = await r.json(); } catch (e) { I18N.d = null; }
  }
  function loadUPlot(base, ver) {
    if (window.uPlot) return Promise.resolve(window.uPlot);
    return new Promise((res, rej) => { const s = document.createElement('script'); s.src = base + '/vendor/uPlot.iife.min.js?v=' + ver; s.onload = () => res(window.uPlot); s.onerror = () => rej(new Error('uPlot')); document.head.appendChild(s); });
  }

  // ------------------------------------------------------------------ pages
  function buildNow(p) {
    const pg = p.$pages.now;
    pg.append(h('div', { class: 'card why-card' }, h('h3', {}, 'Why this plan', p.tip(() => md(T('Read from the plan itself: what it does now and why, the house as a heat store (0 kWh at the comfort target), the next change in the plan, the cheapest heating, the most expensive hour and the {src}. Prices are all-in, per kWh of electricity. Updated with every plan.').split('{src}').join(T(SRC.name))))), p.text(() => whyText(p), 'why-body')));
    pg.append(energyCard(p));
    pg.append(p.chartCard('overview', { note: 'Grey: measured. Blue: the plan (heating), orange: the plan at minimum load (the lowest compressor frequency); dark: its electricity. Line: the all-in price (right axis), dashed where it is a price forecast. ▼ a planned start; along the bottom: hot water (pink) and defrosts (light blue). Hover or tap for the values; COP and cost at that moment appear under the graph. With a second heat source, dark orange: its planned heat.' }));
    pg.append(p.chartCard('room', { note: 'Grey: measured (the room sensor). Blue: the plan; dotted in the legend: HeishaOpt\'s estimate the plan starts from (the reading filtered through the House model), off until clicked. Green line: the target; light green: the band the plan aims to stay in 90% of the time. Orange: the lowest room temperature.' }));
    // the hot-water tank's plan (ADR-0012), only with a tank: the planned Tank runs are also the pink band above
    const tkc = p.chartCard('tank', { note: 'Grey: the tank temperature (measured). Blue: the tank temperature the plan expects. Pink (right axis): the planned Tank runs, their electricity; also pink in the graph above. The plan heats the house or the tank in each step and warms the house before a run where that is cheaper. With *Plan hot water* on (mode on) HeishaOpt starts the runs; in mode shadow they are shown only. Off: the plan leaves the hot water out and the heat pump heats the tank by its own rules.' });
    tkc.classList.add('tank-plan');
    // Plan hot water's state in a card of its own: a graph card carries no paragraph under the graph (its text is behind the (i))
    const tks = h('div', { class: 'card tank-steer' }, p.text(() => tankSteerText(p), 'note'), p.text(() => tankOutsideText(p), 'note'), p.text(() => tankFloorText(p), 'note'), p.text(() => tankParkText(p), 'note'));
    p.blocks.push({ update: () => { tkc.classList.toggle('hide', !p.ws.tank); tks.classList.toggle('hide', !p.ws.tank); } });
    pg.append(tkc, tks);
  }
  // Weather: the measured weather and the forecast the plan uses, and the learned shift of the air at the outdoor unit
  function buildWeather(p) {
    const pg = p.$pages.weather;
    const om = '[Open-Meteo.com](https://open-meteo.com) (CC BY 4.0), the only weather source';
    const fc = T('Grey: measured. Blue: the forecast, from ') + om + '.', fco = T('Grey: the past hours, blue: the forecast the plan uses, both from ') + om + T(' (no weather sensors of your own).');
    const w = h('div', { class: 'grid2' }, p.chartCard('outdoor', { note: fc + T(' The air at the outdoor unit (Open-Meteo + the learned local shift for sun and wind), measured and forecast alike; Open-Meteo\'s own forecast and the heat pump\'s own outdoor sensor (raw HeishaMon: about 5 K low with the alternative sensor on) are in the legend, off until clicked.') }),
      p.chartCard('sun', { note: fco }), p.chartCard('wind', { note: fco }), p.chartCard('rh', { note: fco }));
    pg.append(h('div', { class: 'card' }, h('h2', {}, 'Weather'), w));
    pg.append(h('div', { class: 'card' }, h('h3', {}, 'Air at the outdoor unit'), p.text(() => {
      const v = (k) => pv(p, k), o = v('air_offset'), su = v('air_sun'), wi = v('air_wind');
      if (o == null && su == null && wi == null) return md('Not learned yet: the Local fit learns how the air at your outdoor unit differs from Open-Meteo\'s temperature (offset, sun and wind).');
      return md(T('Learned by the Local fit: the air at the unit = Open-Meteo') + ' ' + (o == null ? '' : (o < 0 ? '− ' : '+ ') + fx(Math.abs(o), 2) + ' K') + (su == null ? '' : ', ' + (su < 0 ? '− ' : '+ ') + fx(Math.abs(su), 2) + T(' K per 100 W/m² sun')) + (wi == null ? '' : ', ' + (wi < 0 ? '− ' : '+ ') + fx(Math.abs(wi), 2) + T(' K per 10 km/h wind')) + '.');
    }, 'note')));
  }
  function buildHp(p) {
    const pg = p.$pages.hp;
    pg.append(p.chartCard('heat', { note: 'Grey: the House heat power (measured: corrected flow × corrected ΔT); pink: the Hot water heat power (corrected alike). Blue: the plan, orange: at minimum load. Dashed: the most it can give (grey), the live cap (red) and the most under the plan power limit (purple). Brown, olive, grey areas: the Other heat sources (a stove, an airco, an electric heater: observed, not steered), each while it is on, its heat measured or learned (empty while on with its heat not learned yet); dashed brown: the plan\'s assumption (the heat now, fading out).' }));
    const hy = h('div', { class: 'row2' }, p.chartCard('hybrid', { note: 'The plan: blue the heat pump\'s heat, orange the {src}\'s.' }), h('div', { class: 'card' }, p.text(() => hybridText(p))));
    p.blocks.push({ update: () => hy.classList.toggle('hide', p.setting('hybrid', 'switch') !== true) });
    pg.append(hy);
    pg.append(p.chartCard('elec', { note: 'Grey: measured. Blue: the plan. Dashed: the power limits and the most it can use.' }));
    pg.append(p.chartCard('cop', { note: 'Grey: measured COP (15 min, space heating: the corrected heat ÷ electricity). Blue: the plan\'s expected COP. Shaded: when it ran and when the plan runs it.' }));
    pg.append(p.chartCard('hz', { note: 'Grey: the reading. Blue: the plan\'s estimate and the frequency control\'s estimate (light blue); green dashed: wanted. Red dashed: the live cap, grey dashed: the Frequency limits, purple: under the plan power limit. Short strokes: the last frequency moves (blue down, orange up; the green tick is the wanted frequency). Zoom in to see the frequency control minute by minute.' }));
    pg.append(p.chartCard('water', { note: 'Grey: flow and return, corrected for the sensors\' offset (the label says when the correction is off or not estimated yet). Blue: the plan, on the same corrected scale (off: the water cooling down). Purple: the water target the heat pump has; green dashed: the target HeishaOpt sends — both for the heat pump\'s own raw reading, so with the correction on the corrected flow sits the sensors\' offset below them. Along the bottom: hot water (pink), defrosts (light blue).' }));
    pg.append(p.chartCard('pump', { note: 'Grey: measured, corrected for the flow sensor\'s zero. Blue: the flow the pump steering is expected to set (0: heat pump and pump stopped in an off step).' }));
    const now = h('div', { class: 'card' }, h('h2', {}, 'What the heat pump does now'), p.tiles([
      { label: 'Heat power now (house + hot water, corrected)', icon: 'mdi:fire', value: () => fmtU(p.sv(p.E('heat_power')), 'kW'), eid: () => p.E('heat_power') },
      { label: 'Hot water heat power (corrected)', icon: 'mdi:water-boiler', when: () => HW(p), value: () => fmtU(p.sv(p.E('hot_water_heat_power')), 'kW'), eid: () => p.E('hot_water_heat_power') },
      { label: 'Planned water temperature (corrected scale)', icon: 'mdi:thermometer-water', value: () => fmtU(p.sv(p.E('plan_flow')), '°C'), eid: () => p.E('plan_flow') },
      { label: () => p.waterLabel('Flow / return now'), icon: 'mdi:waves-arrow-right', value: () => { const c = p.waterCorr() != null, f = p.sv(c ? p.E('corrected_flow_temperature') : p.S('outlet')), r = p.sv(c ? p.E('corrected_return_temperature') : p.S('inlet'));
        return (f == null ? '–' : fx(f, 1)) + ' / ' + fmtU(r, '°C'); }, eid: () => p.waterCorr() != null ? p.E('corrected_flow_temperature') : p.S('outlet') },
      { label: () => p.st(p.E('corrected_flow_rate')) ? T('Pump flow now (corrected)') : T('Pump flow now (raw HeishaMon)'), icon: 'mdi:pump', value: () => fmtU(p.sv(p.st(p.E('corrected_flow_rate')) ? p.E('corrected_flow_rate') : p.S('pump_flow')), 'l/min'),
        eid: () => p.st(p.E('corrected_flow_rate')) ? p.E('corrected_flow_rate') : p.S('pump_flow') },
      { label: 'Compressor', icon: 'mdi:sine-wave', value: () => fmtU(num(p.attr('water_target').compressor_freq), 'Hz'), eid: () => p.E('water_target') },
      { label: 'Efficiency now (COP, from the corrected heat)', icon: 'mdi:gauge', value: () => fx(p.sv(p.E('cop_now')), 1), eid: () => p.E('cop_now') },
      { label: 'Alternative outdoor sensor', icon: 'mdi:thermometer-chevron-down', when: () => p.setting('use_alt', 'switch') === true, value: () => ((p.st(p.E('alt_sensor')) || {}).state || '–') + (p.attr('alt_sensor').reason ? ' · ' + p.attr('alt_sensor').reason : ''), eid: () => p.E('alt_sensor') },
    ]), p.text(() => freqText(p)), p.text(() => steeringText(p)), p.details('Water sensors, flow sensor and Water loop model', [p.text(() => sensorsText(p))], false, 'sensors'));
    pg.append(now);
  }
  function buildCost(p) {
    const pg = p.$pages.cost;
    pg.append(p.chartCard('price', { note: 'Grey: measured. Blue: the plan; dashed: a price forecast from [EpexPredictor](https://github.com/b3nn0/EpexPredictor), until the real prices are published. Green background: the cheapest third of the plan\'s hours, red: the dearest third. Shaded: when it ran (grey) and when the plan runs it (blue; orange at minimum load).' }));
    pg.append(p.chartCard('cost', { note: 'Grey: the measured electricity × the all-in price. Blue: the plan.' }));
    pg.append(h('div', { class: 'card' }, h('h2', {}, 'Costs & savings'), p.tiles([
      { label: 'Plan cost per day', icon: 'mdi:cash', value: () => money(p.sv(p.E('plan_cost')), ' '), eid: () => p.E('plan_cost') },
      { label: 'Thermostat (plan comparison), per day', icon: 'mdi:thermostat', value: () => money(p.attr('plan_cost').baseline_cost, ' '), eid: () => p.E('plan_cost'),
        tip: () => md(T('A thermostat that holds your comfort target all day, whatever the price, with the same heat pump, house, weather and minimum times as the plan. Heat that one of them leaves in the house at the end counts too, at what it costs to make.')) },
      { label: 'Plan saving per day (expected)', icon: 'mdi:piggy-bank-outline', value: () => money(p.sv(p.E('plan_saving')), ' '), eid: () => p.E('plan_saving') },
      { label: () => p.tariffKind() === 'fixed' ? T('kWh saved (measured), last 30 days') : T('Measured saving, last 30 days'), icon: 'mdi:piggy-bank', value: () => measuredSaving(p, 30) },
      { label: () => p.tariffKind() === 'fixed' ? T('kWh saved (measured), all days') : T('Measured saving, all days'), icon: 'mdi:sigma', value: () => measuredSaving(p, 9999) },
      { label: '1 °C cooler saves per day', icon: 'mdi:thermometer-minus', value: () => money(p.sv(p.E('saving_k_day')), ' '), eid: () => p.E('saving_k_day') },
      { label: 'Electricity per day (plan)', icon: 'mdi:lightning-bolt', value: () => fx(p.attr('plan_cost').electricity_kwh, 1) + ' kWh', eid: () => p.E('plan_cost') },
      { label: 'Heat per day (plan)', icon: 'mdi:fire', value: () => fx(p.attr('plan_cost').heat_kwh, 1) + ' kWh', eid: () => p.E('plan_cost') },
      // the planned Tank runs (ADR-0012), only when the plan holds the tank: in the plan cost, and the heat pump's own
      // reheat in the thermostat comparison
      { label: 'Hot water per day (plan)', icon: 'mdi:water-boiler', when: () => p.attr('plan_cost').tank_cost != null, eid: () => p.E('plan_cost'),
        value: () => { const a = p.attr('plan_cost'); return money(a.tank_cost, ' ') + ' · ' + fx(a.tank_electricity_kwh, 1) + ' kWh'; },
        tip: () => { const a = p.attr('plan_cost'); return md(T('The planned Tank runs (') + (a.tank_runs || 0) + T(' in the plan): their electricity, included in the plan cost. The thermostat comparison includes the heat pump\'s own reheat (a run whenever the tank falls the reheat delta below the Normal tank target): € ') + fx(a.tank_baseline_cost, 2) + T(' per day.')); } },
    ])));
    const per = h('div', { class: 'chips' }), sel = LS.get('costPer', 'day');
    for (const [k, l] of [['day', 'Per day, 14 days'], ['week', 'Per week, 12 weeks'], ['month', 'Per month, 12 months']]) per.append(h('button', { class: 'chipbtn' + (k === sel ? ' on' : ''), onclick: (e) => { LS.set('costPer', k); for (const b of per.children) b.classList.toggle('on', b === e.currentTarget); for (const c of p.costCharts) { c.builtFor = null; } p.refreshXY(); } }, l));
    pg.append(per);
    const e = p.xyCard({ title: 'Energy', h: 220, data: (pp) => energyBars(pp, 'energy'), empty: 'No long-term statistics yet.',
      note: 'From the recorder\'s long-term statistics. Bars: Heat delivered to house (grey) and to hot water (pink, on top); dark bar inside: electricity. Line: the measured COP of the period.' });
    const c = p.xyCard({ title: 'Cost and saving', h: 200, data: (pp) => energyBars(pp, 'cost'), empty: 'No long-term statistics yet.',
      note: 'Grey bars: the measured electricity × the all-in price, hour by hour. Green bars: the **Measured saving**: what a plain thermostat (a weather-compensated heating curve that holds your comfort reference, no optimisation) would have cost on the same days, simulated with the House model on the measured weather and prices, less what it cost (heating; hot water too once the Tank model is learned, against the heat pump\'s own reheat). Green line (right axis): the saving added up. Red dots: days not compared (too little data, the second heat source ran, no price or the model disagrees with the meter); hover for the reason. Blue line: what the plans expected per day. Computed every night for the day before.' });
    p.costCharts = p.xy.slice(-2);
    pg.append(e, c);
  }
  function buildLearned(p) {
    const pg = p.$pages.learned;
    pg.append(h('div', { class: 'card' }, h('h2', {}, 'What it learned'), p.tiles(learnedTiles(p))));
    pg.append(h('div', { class: 'grid2' }, p.xyCard(HEAT_DEMAND), p.xyCard(Object.assign({ tipExtra: (pp) => { const t = maxRoomText(pp); return t ? '<hr>' + t : ''; } }, MAX_ROOM))));
    pg.append(h('div', { class: 'grid2' }, p.xyCard(HEAT_CURVE), p.xyCard(WATER_LOOP)));
    pg.append(h('div', { class: 'grid2' }, p.xyCard(FREQ_LIMITS), p.xyCard(COP_SCATTER)));
    pg.append(h('div', { class: 'grid2' }, p.xyCard(MODEL_CHECK), p.xyCard(MODEL_ERROR)));
    const pump = p.xyCard(PUMP_CURVE); pump.append(p.text(() => pumpCal(p) ? '' : T(NO_PUMP_CAL), 'derived nopumpcal'));
    pg.append(h('div', { class: 'grid2' }, pump));
    pg.append(h('div', { class: 'note' }, 'Learn now and the other actions: Settings → Learned values.'));
  }
  // the actions (buttons): on the Settings tab, next to what they change
  const LEARN_ACTIONS = [{ section: 'Learn' }, { key: 'activity', dom: 'sensor', name: 'Busy with', tip: 'What HeishaOpt is doing now: learning, a pump calibration, or nothing.' },
    { key: 'fit_now', dom: 'button', name: 'Learn now', tip: 'Fit the House and Water loop models on your own history now, instead of waiting for the nightly fit. A second press is refused until it is done.' },
    { key: 'apply_fit', dom: 'button', name: 'Use the learned values', tip: 'Take the last fit\'s values into use now (with *Apply a fit automatically* off, a fit is only used after this).' }];
  const PLAN_ACTION = [{ key: 'replan_now', dom: 'button', name: 'Plan again now', tip: 'Make a new plan now instead of at the next 15-minute step.' }];
  function buildExplore(p) {
    const pg = p.$pages.explore, card = h('div', { class: 'card' }), picker = h('div', { class: 'picker' });
    const hash = (location.hash.match(/explore=([\w,]+)/) || [])[1];
    let sel = hash ? hash.split(',').filter((q) => QMAP[q]) : LS.get('explore', EXPLORE_PRESETS.Overview), show = LS.get('exploreShow', 'both');
    const spec = { title: 'Explore', h: 280, series: [], marks: ['events'], shade: false };
    const chart = new TimeChart(p, 'explore', spec); p.charts.set('explore', chart);
    const units = () => [...new Set(sel.map((q) => QMAP[q].unit))];
    const apply = () => {
      spec.series = sel.flatMap((q) => QMAP[q].ser).filter((s) => show === 'both' || (show === 'm' ? SERIES[s].kind !== 'p' : SERIES[s].kind !== 'm'));
      LS.set('explore', sel); LS.set('exploreShow', show);
      drawPicker(); chart.key = null; p.refreshCharts();
    };
    let hadTank = !!p.ws.tank;
    p.blocks.push({ update: () => { if (!!p.ws.tank !== hadTank) { hadTank = !!p.ws.tank; drawPicker(); } } });   // the tank chip only with a tank
    const drawPicker = () => {
      const u = units();
      picker.replaceChildren(
        h('div', { class: 'grp' }, h('span', { class: 'gl' }, 'Presets'), Object.entries(EXPLORE_PRESETS).map(([n, qs]) => h('button', { class: 'chipbtn' + (qs.join() === sel.join() ? ' on' : ''), onclick: () => { sel = qs.slice(); apply(); } }, n)),
          h('button', { class: 'chipbtn', onclick: () => { sel = LS.get('exploreCustom', []); apply(); } }, 'Custom'),
          h('button', { class: 'chipbtn', title: 'Save this choice as Custom (this browser)', onclick: () => LS.set('exploreCustom', sel) }, 'Save as Custom'),
          h('button', { class: 'chipbtn', title: 'Copy a link to this choice', onclick: () => copyText(p, location.origin + location.pathname + '#explore=' + sel.join(','), 'Link copied') }, 'Copy link')),
        h('div', { class: 'grp' }, h('span', { class: 'gl' }, 'Show'), [['both', 'Measured + plan'], ['m', 'Measured'], ['p', 'Plan']].map(([k, l]) => h('button', { class: 'chipbtn' + (show === k ? ' on' : ''), onclick: () => { show = k; apply(); } }, l))),
        ...QUANT.map(([g, qs]) => h('div', { class: 'grp' }, h('span', { class: 'gl' }, g), qs.filter(([id]) => (id !== 'tank' || p.ws.tank) && (id !== 'hw' || HW(p))).map(([id, label]) => {
          const on = sel.includes(id), unit = QMAP[id].unit, third = !on && u.length >= 2 && !u.includes(unit);
          return h('button', { class: 'chipbtn' + (on ? ' on' : ''), disabled: third, title: third ? T('A third unit (') + unit + T('): remove a graph in ') + u.join(T(' or ')) + T(' first') : unit,
            onclick: () => { sel = on ? sel.filter((x) => x !== id) : sel.concat(id); apply(); } }, L(label));
        }))));
    };
    card.append(h('h2', {}, 'Explore: pick any series', p.tip('Combine series in one graph. Measured and plan of a quantity come together; at most two units (left and right axis). The choice is kept in this browser; "Copy link" shares it.', 'About this graph')), picker, chart.el);
    pg.append(card);
    spec.series = sel.flatMap((q) => QMAP[q].ser); drawPicker();
    spec.series = spec.series.filter((s) => show === 'both' || (show === 'm' ? SERIES[s].kind !== 'p' : SERIES[s].kind !== 'm'));
  }
  // the setting rows of the Settings tab (docs/settings-placement.md): entities, setup and advanced settings alike, each
  // with its explanation (tip) behind an (i); the setup and advanced ones are saved through ha/panel_settings.py
  const altOn = (p) => p.setting('use_alt', 'switch') === true;
  const pumpDeltaT = (p) => /^delta/i.test(String((p.st(p.S('pump_mode')) || {}).state || ''));   // TOP106 ΔT: offer max duty (#72)   // the alternative outdoor sensor's rows only with it on
  // the comfort styles: how firmly the plan holds the target (plan/comfort.py)
  const STYLES = { comfort: 'Comfort', balanced: 'Balanced', flexible: 'Flexible', own: 'Own value (under Advanced)' };
  const STYLE_TEXT = { comfort: 'Stays as close to the target as it can.', balanced: 'Shifts a little heating to cheaper hours. Small differences you will hardly notice.',
    flexible: 'Uses your house more as storage: a little warmer in cheap hours, a little cooler in dear ones.', own: 'The range under Advanced decides how far the room may move.' };
  const optLabel = (key, o) => key === 'hybrid_source' && SRC_KINDS[o] ? SRC_KINDS[o][0] : key === 'comfort_style' && STYLES[o] ? STYLES[o] : o;
  const COMFORT_ROWS = [{ key: 'target_temp', dom: 'number', name: 'Comfort target', tip: 'The room temperature the plan aims for, day and night.' },
    { key: 'comfort_style', dom: 'select', name: 'Comfort style', tip: '**Comfort** stays as close to the target as it can. **Balanced** shifts a little heating to cheaper hours. **Flexible** uses your house more as storage. The further from the target, the more it has to save.' }];
  // the band the plan aims for around a target (°C), as numbers and as a sentence; null without a range or target, or
  // outside the comfort hours (free)
  const aimAt = (p, t, free) => { const k = (p.ws.comfort || {}).range; return k > 0 && t != null && !free ? { lo: t - k, hi: t + k, k } : null; };
  const freeText = () => T('Outside the comfort hours only the lowest room temperature counts.');
  const aimText = (b) => b ? ' ' + T('Aims to stay between {a} and {b} °C, 90% of the time.').split('{a}').join(fx(b.lo, 1)).split('{b}').join(fx(b.hi, 1)) : '';
  // the band the plan aims for, and the one the real room stayed within (panel_data "comfort": plan/comfort.py)
  const comfortBand = (p) => { const c = p.ws.comfort || {}, t = +p.setting('target_temp', 'number'), of = (k) => ({ a: fx(t - k, 1), b: fx(t + k, 1) }), fill = (s, v) => Object.keys(v).reduce((x, k) => x.split('{' + k + '}').join(v[k]), s);
    return !c.range || !isFinite(t) ? '' : '\n\n**' + fill(c.hours ? T('Aims to stay between {a} and {b} °C from {from} until {until}, 90% of that time.') : T('Aims to stay between {a} and {b} °C, 90% of the time.'), Object.assign({ from: (c.hours || [])[0], until: (c.hours || [])[1] }, of(c.range))) + '**' + (c.hours ? ' ' + freeText() : '') + (c.room ? ' ' + fill(T('Last {n} days: between {a} and {b} °C.'), Object.assign({ n: c.room.days }, of(c.room.within))) : ''); };
  // what the chosen style means, and its band
  const styleNote = (p) => { const k = p.setting('comfort_style', 'select'); return (STYLE_TEXT[k] ? T(STYLE_TEXT[k]) : '') + comfortBand(p); };
  const POWER_ROWS = [{ key: 'power_limit', dom: 'number', name: 'Power limit now (0: none)', tip: 'Applied at once (0: none). The heat pump changes its frequency in steps about once a minute, so it settles under a new limit within a few minutes.' }, { key: 'power_limit_plan', dom: 'number', name: 'Power limit for the plan (0: none)', tip: 'Takes effect with the next plan, within about 15 minutes (0: none).' }];
  const HYBRID_NOW_ROWS = [{ key: 'hybrid_available', dom: 'switch', name: '{src} available now', tip: 'Off: the plan leaves the {src} off (for an automation, e.g. home or away).' }, { key: 'hybrid_gas_price', dom: 'number', name: 'Fuel price (gas per m³, pellets per kg)', tip: 'The fuel price the plan weighs against electricity.' }];
  const STEER_ROWS = [{ key: 'control_target', dom: 'switch', name: 'Steer the water target', tip: 'Send the planned water target to the heat pump.' }, { key: 'control_curve', dom: 'switch', name: 'Set the heating curve from the House model after each fit', tip: 'After each fit HeishaOpt writes the heating curve the House model needs to the heat pump. While HeishaOpt steers (zone 1 in direct mode) the heat pump does not use it: it is the fallback. HeishaMon\'s rules, and the heat pump without HeishaOpt, heat by it. Best left on.' },
    { key: 'control_hp_off', dom: 'switch', name: 'Stop the heat pump and its pump in planned off steps', tip: 'Not with a hot-water tank.' }, { key: 'control_pump', dom: 'switch', info: (q) => q.attr('pump').duty_is_cap ? T('On the H series this probably has no effect: the heat pump sets the pump speed itself.') : null, name: 'Steer the pump duty (needs a pump calibration)', tip: 'Set the pump duty to the flow the plan needs. Needs a pump calibration (What it learned → Calibrate the pump).' },
    { key: 'control_heater', dom: 'switch', name: 'Steer the Backup heater (the plan uses it when that is worth its cost)', tip: 'On: the plan uses the backup heater as a second heat source, only when its heat is worth the cost: 1 kWh of electricity gives 1 kWh of heat, much less than the heat pump\'s. That is mostly when the heat pump can\'t keep the house warm enough, and then in the cheapest hours. HeishaOpt keeps it blocked the rest of the time. Off: the heat pump\'s own settings decide, e.g. *Heater on outdoor temp* in HeishaMon (below that outdoor temperature the heat pump may use the heater).' }];
  const market = (p) => p.tariffKind() === 'dynamic' && p.setting('price_source', 'select') === 'market';   // the prices from EpexPredictor, no price sensor
  const PRICE_ROWS = [{ key: 'price_source', dom: 'select', name: 'Dynamic prices from', tip: 'EpexPredictor: the day-ahead prices and their forecast from [EpexPredictor](https://github.com/b3nn0/EpexPredictor). sensor: your own price sensor (Sources and sensors).', when: (p) => p.tariffKind() === 'dynamic' },
    { key: 'price_hourly', dom: 'switch', name: 'Billed per hour', tip: 'On: the average price of each hour. Off: the price of each quarter hour.', when: market },
    { key: 'price_incl', dom: 'switch', name: 'Price already includes tax and VAT', tip: 'On: the price sensor holds the all-in price already; markup, energy tax and VAT are not added.', when: (p) => !market(p) }, { key: 'markup', dom: 'number', name: 'Supplier markup', tip: 'All-in price per kWh = (price + markup + energy tax) × (1 + VAT).' },
    { key: 'energy_tax', dom: 'number', name: 'Energy tax', tip: 'Per kWh, before VAT.' }, { key: 'vat', dom: 'number', name: 'VAT', tip: 'On the price + markup + energy tax.' }, { key: 'price_forecast', dom: 'switch', name: 'Plan past the last known price with a price forecast', tip: 'Day-ahead prices come around 13:00; until then the plan continues with the forecast of [EpexPredictor](https://github.com/b3nn0/EpexPredictor), dashed in the graphs.', when: (p) => p.tariffKind() === 'dynamic' && !market(p) },
    { key: 'price_zone', dom: 'select', name: 'Price zone', tip: 'auto: from the country set in Home Assistant. Denmark and Sweden have several zones: choose yours.', when: (p) => p.tariffKind() === 'dynamic' }];
  const hybridOn = (p) => (p.ws.settings || {}).hybrid === true;   // the rest of the section only with a second heat source
  const HYBRID_SETUP_ROWS = [{ key: 'hybrid', dom: 'switch', name: 'Hybrid: a second heat source', tip: 'A second heat source the plan may use: a gas boiler, an electric element, a pellet stove or an airco.' }, { key: 'hybrid_source', dom: 'select', name: 'Kind (gas boiler, electric element, pellet stove, airco)' },
    { key: 'hybrid_modulating', dom: 'switch', name: 'Takes a level or water temperature (off: on/off)', tip: 'On: it takes a level or a water temperature. Off: on/off only, at its maximum.' }, { key: 'hybrid_boiler_min_kw', dom: 'number', name: 'Minimum output' },
    { key: 'hybrid_boiler_max_kw', dom: 'number', name: 'Maximum output' }, { key: 'hybrid_min_on', dom: 'number', name: 'Own minimum on time (0: as the heat pump)' },
    { key: 'hybrid_min_off', dom: 'number', name: 'Own minimum off time (0: as the heat pump)' }, { section: 'Fuel (Hybrid boiler, pellet stove)' },
    { key: 'hybrid_gas_kwh_m3', dom: 'number', name: 'kWh per unit (gas 9.77, pellets ~4.8)', tip: 'Gas 9.77 kWh per m³, pellets about 4.8 per kg.' }, { key: 'hybrid_boiler_eff', dom: 'number', name: 'Efficiency', tip: 'Of a fuel source (boiler, pellet stove).' },
    { section: 'Electric (element, airco)' }, { key: 'hybrid_cop_7', dom: 'number', name: 'COP at +7 °C (element 1)', tip: 'Of an electric source: element 1, an airco e.g. 4.' }, { key: 'hybrid_cop_m7', dom: 'number', name: 'COP at −7 °C (element 1)', tip: 'Of an electric source: element 1, an airco e.g. 2.5.' },
    { section: 'In the water circuit (Hybrid boiler, element)' }, { key: 'hybrid_parallel', dom: 'switch', name: 'May run with the heat pump', tip: 'A source in the water circuit may run together with the heat pump (a room source always may).' }, { key: 'hybrid_boiler_flow_max', dom: 'number', name: 'Highest water temperature' }];
  const OPTIONS_ROWS = [{ section: 'Comfort' }, { key: 'room_below', dom: 'number', name: 'Lowest room temperature: this far below the target', tip: 'The plan never lets the room get cooler than this. HeishaOpt warns when it stays below for an hour without heating. At least 0.5 °C more than the temperature may vary.' },
    { key: 'comfort_range', dom: 'number', when: (p) => p.setting('comfort_style', 'select') === 'own', name: 'Temperature may vary by ±', tip: 'How far the plan may usually let the room move from the target. A larger value saves more. Sun, visitors or very cold weather can cause larger differences. Comfort is 0.2, Balanced 0.3 and Flexible 0.5 °C.' },
    { key: 'comfort_from', dom: 'time', name: 'Comfort hours from', tip: 'The target counts only between this time and *Comfort hours until*, for example 17:00 to 23:00. Outside them the room may cool down to the lowest room temperature, and the plan chooses the best moment to warm it up again. The same time in both: all day. It saves most in houses that cool down quickly. On cold days the heat pump may run harder just before the hours start.' },
    { key: 'comfort_until', dom: 'time', name: 'Comfort hours until', tip: 'A time before *Comfort hours from* means the next day.' },
    { section: 'Water limits' }, { key: 'flow_max', dom: 'number', name: 'Highest flow temperature', tip: 'The hottest water HeishaOpt may ask for; also the temperature the emitters\' maximum output is computed at. Your own limit: not from the heating curve.' },
    { key: 'fallback_target', dom: 'number', name: 'Fallback water target (mode on, no valid plan)', tip: 'Sent once in mode on when there is no valid plan; then it waits.' },
    { section: 'Controller' }, { key: 'min_on', dom: 'number', name: 'Run at least', tip: 'Also enforced live on the heat pump.' }, { key: 'min_off', dom: 'number', name: 'Stay off at least', tip: 'Also enforced live on the heat pump.' },
    { key: 'override_pause_min', dom: 'number', name: 'Pause after a change by someone else', tip: 'Mode on: when someone else changes a value HeishaOpt steers (another automation, a HeishaMon rule, the heat pump\'s own controls), HeishaOpt leaves that value alone this long. Resume steering ends the pause at once.' },
    { key: 'resume_steering', dom: 'button', name: 'Resume steering', tip: 'Ends every pause after a change by someone else at once: HeishaOpt steers with the plan again.' },
    { section: 'Pump' }, { key: 'pump_min_flow', dom: 'number', name: 'Minimum flow while running', tip: 'The pump steering never sets less while the heat pump runs.' }, { key: 'pump_max_flow', dom: 'number', name: 'Maximum flow while heating', tip: '0: no limit. The pump steering never sets more while heating, for example against flow noise in radiators. The minimum flow wins if the two clash. Hot water and defrost keep your own duty.' }, 
    { key: 'calibrate_pump', dom: 'button', info: (q) => { const at = isoS(q.attr('pump').calibrated); return at ? T('last calibrated') + ' ' + tf(at, 'dmhm') + ' (' + ago(at) + ')' : T('not calibrated yet') + (q.attr('pump').duty_is_cap ? '. ' + T('On the H series the heat pump sets the pump speed itself; the max pump duty is probably only an upper limit. The calibration may stop without a result.') : ''); }, name: 'Calibrate the pump (turns the compressor off for about 15 minutes)', confirm: 'The pump calibration turns the compressor off for about 15 minutes. Start it now?', tip: 'Starts at once (mode on): HeishaOpt turns the compressor off, then steps the max pump duty through about ten values, about a minute each, and measures the speed and the flow, so *Steer the pump duty* can aim for a flow. The chip at the top shows its progress.' },
    { key: 'pump_max_duty_mode', when: pumpDeltaT, dom: 'button', name: 'Switch the pump to maximum duty mode', confirm: 'Switch HeishaMon\'s pump flow rate mode from ΔT to maximum duty? The pump then always runs at the max pump duty, also when HeishaOpt is off or paused; set it back on the heat pump or in HeishaMon (SetPumpFlowrateMode).', tip: 'HeishaMon reports the pump flow rate mode (TOP106) as ΔT: the unit then runs the pump itself and the max pump duty only caps it, so the calibration and *Steer the pump duty* cannot set the flow.' },
    { section: 'Alternative outdoor sensor' }, { key: 'use_alt', dom: 'switch', name: 'Use the alternative outdoor sensor (see README)', tip: 'An NTC on the heat pump\'s alternative outdoor input reads about 4–5 K low, which unlocks higher frequency steps at a lower COP. At your own risk (README).' }, { key: 'control_alt', when: altOn, dom: 'switch', name: 'Steer the alternative outdoor sensor', tip: 'Let HeishaOpt switch the alternative sensor on and off in mode on; needs the defrost guard on HeishaMon.' },
    { key: 'alt_offset_k', when: altOn, dom: 'number', name: 'Reading offset at 0 °C', tip: 'Learned: how far the alternative sensor reads from the real outdoor temperature at 0 °C (its reading = T + offset + slope × T). Used only with the alternative sensor on. 0: it counts as a normal outdoor sensor until HeishaOpt measures an offset.' }, { key: 'alt_slope', when: altOn, dom: 'number', name: 'Offset slope per K outdoor', tip: 'Learned: how the offset changes per degree outdoor (its reading = T + offset + slope × T). Used only with the alternative sensor on.' }];
  // *Plan hot water* (ADR-0012 stage 4; panel_data tank.steer): switched on or off, available or why not, what it does
  // now, runs that did not start today; the L all-in-one's Smart DHW night block when runs at night did not start
  function tankSteerText(p) {
    const s = (p.ws.tank || {}).steer;
    if (!s) return '';
    let out;
    if (s.on) out = T('**Plan hot water** is on: HeishaOpt starts the planned Tank runs (it raises the Tank target for a moment, so the heat pump starts calmly by itself; Force DHW only when that does not work) and keeps the Tank target at the Tank floor between them. The Tank target of a run is the Normal tank target, or up to the Maximum tank target where the plan stores heat for dearer hours.') + (s.reason ? T(' Now: ') + s.reason + '.' : '');
    else if (!s.available) out = (s.switch ? T('**Plan hot water** is on but cannot steer: ') : T('**Plan hot water** is not available: ')) + (s.why || '–') + '.';
    else if (s.switch) out = T('**Plan hot water** is on; it starts the planned runs only in mode on (with a steered Model).');
    else out = T('**Plan hot water** is off: the plan leaves the hot water out; the heat pump heats the tank by its own rules.');
    if (s.fails_today) out += T(' Planned runs that did not start today (Force DHW sent, the valve not on the tank within 10 minutes): ') + s.fails_today + (s.blocked ? T('; no more runs are planned today, the heat pump reheats by itself.') : '.');
    if (s.night_block && (s.fails || []).some((f) => f.night)) out += T(' An L all-in-one: its *Smart DHW* setting (customer menu) blocks tank heating from 20:00 to 05:00 and HeishaOpt cannot read it. Turn it off, or planned runs at night will not start.');
    return md(out);
  }
  // a run planned outside the hot-water hours (tank_plan.outside_run), on a line of its own
  function tankOutsideText(p) {
    const s = (p.ws.tank || {}).steer;
    return s && s.outside_run ? md(T('**Outside the hours for hot water:** a run is planned at @1, to keep the tank above the Tank floor. If this happens often, choose longer hours or a higher Maximum tank target (Settings → Advanced → Hot-water tank).').split('@1').join(tf(s.outside_run, 'dhm'))) : '';
  }
  // the Tank floor set lower than where the heat pump starts by itself (tank_plan.own_start)
  function tankFloorText(p) {
    const s = (p.ws.tank || {}).steer;
    return s && s.switch && s.own_start != null ? md(T('**Tank floor:** below @1 °C the heat pump starts by itself (40 °C less its reheat delta), so your lower Tank floor has no effect. The plan counts with @1 °C.').split('@1').join(Math.round(s.own_start))) : '';
  }
  // DHW only between runs (heatpump/dhw_only.py): parked, not possible (and why) or waiting
  function tankParkText(p) {
    const k = ((p.ws.tank || {}).steer || {}).park;
    if (!k || (!k.switch && !k.parked)) return '';
    return md(k.parked && !k.unavailable ? T('**Water pump between runs:** the heat pump is on DHW only, so its water pump stops while the tank is warm. HeishaOpt puts your own operating mode back before the next heating.') : k.unavailable ? T('**Water pump between runs:** switched on, but not possible now: ') + k.unavailable + '.' : T('**Water pump between runs:** switched on. Now: ') + k.reason + '.');
  }
  // the hot-water tank in the plan (ADR-0012), only with a tank (tankSettings)
  const TANK_ROWS = [{ section: 'Hot-water tank' }, { key: 'plan_hot_water', dom: 'switch', name: 'Plan hot water', tip: 'Mode on: HeishaOpt starts the planned Tank runs. It starts a planned run by raising the Tank target for a moment (55 °C at most), so the heat pump starts calmly by itself, and then lowers it to the run\'s own target; Force DHW only when that does not work. Between runs the Tank target is the Tank floor; it ends a run early with the Tank floor (the plan pauses it after the Minimum run time, the room below its lowest temperature, a power limit below the run\'s electricity). It never changes the operating mode: only available when that includes hot water. Off (the default): the plan leaves the hot water out.' }, { key: 'tank_floor', dom: 'number', name: 'Tank floor', tip: 'The plan never lets the tank fall below it (a hard limit, like the room\'s). Below 40 °C you save electricity, with more chance of lukewarm water. The heat pump also starts by itself when the tank is its reheat delta (TOP22) below 40 °C: at 32 °C with a delta of 8. You can\'t set the Tank floor lower than that.' },
    { key: 'tank_target_normal', dom: 'number', name: 'Normal tank target', tip: 'What a planned Tank run heats the tank to, unless the plan stores heat up to the Maximum tank target; the heat pump ends the run at the Tank target it gets. Below 50 °C for the COP; above the Tank floor (else the plan leaves the tank out).' },
    { key: 'tank_target_max', dom: 'number', name: 'Maximum tank target', tip: 'Tank preloading: before dearer hours a planned Tank run may heat the tank above the Normal tank target, up to this, so the dear hours need fewer runs. The plan does it only where it pays, counting the lower COP and the larger standing loss of a hotter tank, and only for hot water used within the plan. Equal to the Normal tank target: no preloading. At most 60 °C, or what your heat pump reaches by itself when that is less: 51 °C for the H, 52 °C for the J and K. Above 50–53 °C many heat slowly. A hotter tank gives hotter tap water: a thermostatic mixing valve after the tank is advised.' },
    { key: 'tank_min_run', dom: 'number', name: 'Minimum run time', tip: 'A planned Tank run is not stopped earlier, also when the room is cold, unless the tank reaches its target or a power limit stops it.' },
    { key: 'dhw_from', dom: 'time', name: 'Hot water from', tip: 'Planned Tank runs only between this time and *Hot water until*, for example 12:00 to 16:00; the plan picks the best moment within them. Outside them it plans a run only when the tank would fall below the Tank floor. The same time in both: any hour. Short hours can cost more, and may need a higher Maximum tank target. A sterilisation run follows the heat pump\'s own schedule.' },
    { key: 'dhw_until', dom: 'time', name: 'Hot water until', tip: 'A run ends by this time, except one that keeps the tank above the Tank floor. A time before *Hot water from* means the next day.' },
    { key: 'control_dhw_only', dom: 'switch', name: 'Stop the water pump between runs (DHW only)', tip: 'Recommended with a hot-water tank: it saves the electricity of a pump that otherwise runs on. In every planned stop (*Stay off at least* sets how short they get) HeishaOpt sets the operating mode to DHW only: the heat pump keeps the tank warm by itself and stops its water pump in between. A few minutes before the next heating it puts your own mode back (Heat+DHW or Auto(Heat)+DHW). Only in mode on, and only with HeishaOpt\'s rules on HeishaMon: they put the mode back when Home Assistant stops (after 3 hours, below 15 °C outdoors). After switching this on, install the rules again (below, under *HeishaMon*). With frost valves and long pipes outside, also switch on the *Frost valve guard* (below, under *HeishaMon*): standing water can cool down so far that the valves open. With short pipes this is usually fine. New: please watch the first days whether the heating comes back.' }];
  function tankSettings(p) {
    const el = p.settings(null, TANK_ROWS);
    el.classList.add('tank-settings');
    p.blocks.push({ update: () => el.classList.toggle('hide', !p.ws.tank) });
    return el;
  }
  // the Glycol share only when HeishaMon reports glycol (with water it does nothing)
  const glycolOn = (p) => (p.ws.liquid || {}).kind === 'glycol';
  const OPTIONS_ROWS_2 = [{ section: 'Fitting' }, { key: 'fit_days', dom: 'number', name: 'Fit window: the last … heating days', tip: 'The House and Water loop model fits use the last this many heating days.' }, { key: 'fit_auto_apply', dom: 'switch', name: 'Apply a fit automatically', tip: 'Use a new fit at once. Off: press *Use the learned values* (What it learned).' },
    { key: 'correct_water_temps', dom: 'switch', name: 'Correct the water temperatures for the sensors\' offset (models)', tip: 'The heat pump\'s water sensors read a little off. On: HeishaOpt corrects them in its models (the heat, the COP) and in the panel. The heat pump and the steering keep the heat pump\'s own readings.' },
    { key: 'glycol_pct', when: glycolOn, dom: 'number', name: 'Glycol share', tip: 'Propylene glycol in the heating liquid, % by volume (your installer knows it; 30 % is common). Used only when the liquid is glycol: 30 % carries about 5 % less heat per litre than water.' }];
  const LEARNED = [['House model', [['heat_loss', 'Heat loss', 'kW/K'], ['heat_loss_wind', 'Extra heat loss per km/h wind', 'kW/K/(km/h)'], ['thermal_mass', 'Thermal mass (room air and furnishings)', 'kWh/K'],
    ['mass_coupling', 'Building-mass coupling', 'kW/K'], ['internal_heat_gain', 'Internal heat gain', 'kW'], ['sun_heat_gain', 'Sun heat gain', 'kW/(W/m²)'],
    ['internal_heat_gain_c1', 'Internal heat gains, daily profile (24 h cos)', 'kW'], ['internal_heat_gain_s1', '… (24 h sin)', 'kW']], 'fit_status'],
    ['Water loop model', [['water_mass', 'Heat store: the water and the floor', 'kWh/K'], ['water_resistance', 'Water temperature above the store', 'K/kW'], ['emitter_u', 'Emitter coefficient U', 'kW/K^n'], ['emitter_n', 'Emitter exponent n', ''], ['off_drop', 'Drop after the heat stops', 'K']], 'water_loop_model'],
    ['Air at the outdoor unit', [['air_offset', 'Offset to Open-Meteo', 'K'], ['air_sun', 'Change per 100 W/m² sun', 'K'], ['air_wind', 'Change per 10 km/h wind', 'K']], 'fit_status']];
  // Contribute: the ways a user helps HeishaOpt support more Models and model them better (GitHub issues the user reviews
  // and submits; only aggregates and local accuracy numbers, never raw data or a location)
  const REPO = 'https://github.com/Heronimonimo/HeishaOpt';
  const DOCS = 'https://heronimonimo.github.io/HeishaOpt/';      // the documentation site (the docs are not on main)
  // Why there is no frequency report yet (support_panel: url None while the sensors are missing, the history is being
  // read, the read failed or it holds fewer than min_hours whole running hours); null once there is one.
  // The report as the form's Report field holds it, for Copy report: the GitHub app (it catches github.com links) and,
// at times, GitHub's own page open the form without the prefilled field (18 Dec 2026); pasting it then still works.
const FREQ_APP_NOTE = 'Opened in the GitHub app, the form comes up empty: the app ignores the filled-in report. Open the link in a browser instead, or click **Copy report** and paste it into the form\'s *Report* field.';
function freqCopy(p, s, box) {
  return h('button', { class: 'chipbtn freqcopy', title: 'Copies the report for the form\'s Report field', onclick: () => {
    const x = s();
    if (!x || !x.text) return;
    const text = x.text;
    copyText(p, text, 'Report copied', () => {
      // copying blocked here too: the report to select and copy by hand (the notice at the top has no box: say so)
      if (!box) { p.toast(T('Copying is blocked in this browser')); return; }
      box.value = text; box.classList.remove('hide'); box.focus(); box.select();
      p.toast(T('Copying is blocked in this browser: the report is selected below, copy it from there'));
    });
  } }, 'Copy report');
}
// Copy to the clipboard. navigator.clipboard exists only on https (a secure context); Home Assistant over plain http
// (common at home) has none, and the buttons did nothing (18 Dec 2026). Then the old way: a selected textarea and
// execCommand('copy'). fail() runs when both are refused.
function copyText(p, text, ok, fail) {
  const done = () => p.toast(T(ok));
  const legacy = () => {
    const ta = document.createElement('textarea');
    ta.value = text; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;opacity:0';
    document.body.appendChild(ta); ta.focus(); ta.select();
    let r = false; try { r = document.execCommand('copy'); } catch (e) { r = false; }
    ta.remove(); return r;
  };
  const fallback = () => { if (legacy()) done(); else if (fail) fail(); else p.toast(T('Copying is blocked in this browser')); };
  if (navigator.clipboard && window.isSecureContext !== false) navigator.clipboard.writeText(text).then(done, fallback);
  else fallback();
}
function freqStatus(s) {
    if (!s) return null;
    // ready to share, but hours in which hot water could not be told apart from heating (#20): a hot-water run goes to the
    // top frequency in any weather and would look like a heating maximum
    if (s.url) return s.hot_water_unfiltered ? s.hot_water_unfiltered + T(' of the running hours could not be checked for hot water (no history of the hot-water heat, 3-way valve or tank temperature). With a tank, add the hot-water heat or tank temperature from HeishaMon in the settings first if you can; the report says how many hours it concerns.') : null;
    if (s.missing && s.missing.length) return T('Needs the compressor frequency and the heat pump\'s own outdoor temperature sensors (HeishaMon) in the settings.');
    if (!s.ready) return T('Reading your history…');
    if (s.error) return T('Could not read the history: ') + s.error;
    return T('Not enough history yet: ') + (s.hours || 0) + ' of ' + s.min_hours + T(' whole running hours. Come back after a few cold days.');
  }
  // Diagnostics for an issue (ha/diagnostics_export.py): the last 60 days per hour and 7 days in detail in one file the user attaches to a Bug report
  // by hand (GitHub takes no file through a new-issue link; nothing is sent anywhere else)
  async function packJson(obj) {
    const text = JSON.stringify(obj);
    if (typeof CompressionStream === 'function') {
      try {
        const blob = await new Response(new Blob([text]).stream().pipeThrough(new CompressionStream('gzip'))).blob();
        return { blob: new Blob([blob], { type: 'application/gzip' }), ext: '.json.gz' };
      } catch (e) { /* a browser without gzip: the plain file */ }
    }
    return { blob: new Blob([text], { type: 'application/json' }), ext: '.json' };
  }
  function diagCard(p, card) {
    const status = h('div', { class: 'note', style: 'margin-top:6px' });
    const issue = h('a', { class: 'chipbtn hide', target: '_blank', rel: 'noopener', title: 'Opens a Bug report with the version, Model, mode and health filled in; attach the downloaded file there' }, 'Open a Bug report');
    const btn = h('a', { class: 'chipbtn', href: '#', title: 'Collects your history and saves it as one file on this device' }, 'Download diagnostics for an issue');
    btn.addEventListener('click', async (ev) => {
      ev.preventDefault();
      if (btn.getAttribute('aria-busy') === 'true') return;
      btn.setAttribute('aria-busy', 'true');
      status.textContent = T('Collecting your history…');
      try {
        const d = await p._hass.callWS({ type: 'wp_optimizer/diagnostics_export' });
        const { blob, ext } = await packJson(d);
        const name = 'heishaopt-diagnostics-' + new Date().toISOString().slice(0, 10) + ext;
        const url = URL.createObjectURL(blob), a = h('a', { href: url, download: name, style: 'display:none' });
        p.shadowRoot.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
        const g = d.diagnostics || {}, q = new URLSearchParams({ template: 'bug_report.yml' });
        if (g.version) q.set('version', g.version);
        if (g.model) q.set('model', g.model);
        if (['shadow', 'on', 'off'].includes(g.mode)) q.set('mode', g.mode);
        if (g.health && g.health.state) q.set('health', g.health.state);
        q.set('diagnostics', T('Attached: ') + name + T(' (drag the file here)'));
        issue.href = REPO + '/issues/new?' + q.toString();
        issue.classList.remove('hide');
        status.textContent = T('Saved: ') + name + ' (' + Math.max(1, Math.round(blob.size / 1024)) + ' kB). ' + T('Open a Bug report and drag the file into Diagnostics and log.');
      } catch (e) {
        status.textContent = T('The diagnostics could not be collected: ') + errText(e);
      } finally { btn.removeAttribute('aria-busy'); }
    });
    return card('Diagnostics for an issue', 'One file for a Bug report, with the last 60 days of data. Per hour over those 60 days: what HeishaOpt learns your house from (room temperature, heat, electricity, and the outdoor temperature, sun and wind, rounded). In more detail over the last 7 days: the 5-minute history of the sensors HeishaOpt reads, the changes of defrost, the three-way valve and the water target, the prices, the current plan, every value it sent (or would have sent, in shadow) with the second and the reason, its starts and pauses, and the diagnostics. GitHub takes no file through a link, so you attach it yourself; nothing is sent anywhere else. No location, no HeishaMon address, no entity names. GitHub issues are public: the room temperature and the energy use show when people are home, so look at the file first if that matters to you.',
      btn, issue, status);
  }
  function buildContribute(p) {
    const pg = p.$pages.contribute, link = (href, label, title) => h('a', { class: 'chipbtn', href, target: '_blank', rel: 'noopener', title: title || '' }, label);
    const card = (title, text, ...btns) => h('div', { class: 'card' }, h('h3', {}, title), typeof text === 'function' ? p.text(text, 'note') : h('div', { class: 'note', html: md(text) }), h('div', { class: 'chips', style: 'margin-top:8px' }, ...btns));
    pg.append(h('div', { class: 'card' }, h('h2', {}, 'Contribute'), h('div', { class: 'note', html: md('HeishaOpt learns every Model from public data and from what users share. Everything below opens a prefilled GitHub issue that you review and submit yourself (a GitHub account is needed); it holds only aggregated numbers, your Model and the HeishaOpt version: no location, no entity names, no raw data.') }),
      h('div', { class: 'chips kofi', style: 'margin-top:8px;align-items:center;gap:8px' },
        h('a', { class: 'chipbtn', href: 'https://ko-fi.com/heronimonimo', target: '_blank', rel: 'noopener', style: 'background:#FF5E5B;border-color:#FF5E5B;color:#fff', title: 'Opens HeishaOpt’s Ko-fi page' }, '☕ Buy me a coffee'),
        h('span', { class: 'note' }, 'HeishaOpt is free and stays free. If it saves you money, a coffee is welcome; never expected.'))));
    // one report (ha/model_report.heat_pump_report): how far the fitted model is off and the frequency limits, whichever the install has.
    // Without either the button opens nothing (it used to open the empty form, which looked like a prefill that failed)
    const freq = h('a', { class: 'chipbtn', target: '_blank', rel: 'noopener', title: 'Opens a prefilled GitHub issue; you review and submit it yourself' }, 'Share heat pump data');
    const freqNote = h('div', { class: 'note', style: 'margin-top:6px' });
    const freqApp = h('div', { class: 'note', style: 'margin-top:6px', html: md(T(FREQ_APP_NOTE)) });
    const freqBox = h('textarea', { class: 'hide freqtext', readonly: '', rows: 8, style: 'width:100%;margin-top:6px;font-family:monospace;font-size:12px' });
    const freqCp = freqCopy(p, () => p.ws.report, freqBox);
    const parts = h('div', { class: 'note', style: 'margin-top:6px' });
    p.blocks.push({ update: () => { const x = p.ws.report, sup = p.ws.support, ok = !!(x && x.url);
      if (ok) { freq.href = x.url; freq.removeAttribute('disabled'); freq.removeAttribute('aria-disabled'); }
      else { freq.removeAttribute('href'); freq.setAttribute('disabled', ''); freq.setAttribute('aria-disabled', 'true'); }
      const li = (on, name, why) => h('div', {}, (on ? '✓ ' : '– ') + name + (on || !why ? '' : ': ' + why));
      swap(parts, li(x && x.model, T('How far the fitted model is off for your unit'), T('not yet, it needs a day of heating and a supported Model')),
        li(x && x.frequency, T('Lowest and highest compressor frequency'), x && x.frequency ? null : freqStatus(sup)));
      freqNote.textContent = (x && x.frequency && freqStatus(sup)) || '';
      freqCp.classList.toggle('hide', !(ok && x.text)); freqApp.classList.toggle('hide', !(ok && x.text)); } });
    pg.append(h('div', { class: 'grid2' },
      card('Your heat pump\'s data', () => md(T('The Model and how well HeishaOpt knows it') + (supportBadge(p) || T(': not known yet')) + T('. Share how it does at your home, in one report with two parts. The first helps your Model become *verified by users*; the second lets HeishaOpt steer it, or checks its limits. The button opens a GitHub issue filled in from your own history; you review and submit it yourself.')), parts, freqNote, freqApp, freq, freqCp, freqBox),
      card('A Model that is not supported yet', 'The list of HeishaMon Models and what is known about each. A Model gets supported once there is public data about it and its frequency limits are known: share your heat pump data above and ask for it.',
        link(DOCS + 'supported-models/', 'Supported Models'), link(REPO + '/issues/new?template=heat_pump_report.yml', 'Ask for my Model')),
      card('Report a problem', T('Something wrong or unclear? First look at *Troubleshooting*. Then open an issue (the *Bug report* form) with what you saw, the HeishaOpt version (') + (p.ws.version || '?') + T('), the state of sensor.wpo_health and, if you can, the diagnostics (Settings → Devices & services → HeishaOpt → ⋮ → Download diagnostics).'),
        link(REPO + '/issues/new/choose', 'Open an issue'), link(REPO + '/issues', 'Known issues'), link(DOCS + 'troubleshooting/', 'Troubleshooting')),
      diagCard(p, card)));
  }
  const TARIFF_ROWS = [{ key: 'tariff', dom: 'select', name: 'Tariff (dynamic; fixed; two-rate)', tip: 'Dynamic: the market prices, or your own price sensor. Fixed: one price. Two-rate: a normal and an off-peak price with its hours.' },
    { key: 'tariff_price', dom: 'number', name: 'Price (fixed; two-rate: normal / peak)', when: (p) => p.tariffKind() !== 'dynamic' },
    { key: 'tariff_offpeak_price', dom: 'number', name: 'Off-peak price', when: (p) => p.tariffKind() === 'two_rate' },
    { key: 'tariff_offpeak_start', dom: 'time', name: 'Off-peak from', when: (p) => p.tariffKind() === 'two_rate' },
    { key: 'tariff_offpeak_end', dom: 'time', name: 'Off-peak until', when: (p) => p.tariffKind() === 'two_rate' },
    { key: 'tariff_offpeak2_start', dom: 'time', name: 'Second off-peak window from', when: (p) => p.tariffKind() === 'two_rate' },
    { key: 'tariff_offpeak2_end', dom: 'time', name: 'Second off-peak window until', when: (p) => p.tariffKind() === 'two_rate' },
    { key: 'tariff_offpeak_weekend', dom: 'switch', name: 'Weekends off-peak all day', when: (p) => p.tariffKind() === 'two_rate' },
    { key: 'tariff_offpeak_holidays', dom: 'switch', name: 'Public holidays off-peak all day', when: (p) => p.tariffKind() === 'two_rate' }];
  const LEARNED_ROWS = LEARNED.flatMap(([g, rows]) => [{ section: g }, ...rows.map(([k, n, u]) => ({ key: 'p_' + k, dom: 'number', name: n, unit: u }))]);
  // the Settings tab: one fold-out per group (Mode and Comfort open), each setting's explanation behind its (i); which
  // fold-outs are open is kept for the browser session
  const SS = { get: (k, d) => { try { const v = sessionStorage.getItem('wpo.' + k); return v == null ? d : v === '1'; } catch (e) { return d; } },
    set: (k, v) => { try { sessionStorage.setItem('wpo.' + k, v ? '1' : '0'); } catch (e) { /* private mode */ } } };
  function buildSettings(p) {
    const pg = p.$pages.settings, cfg = '/config/integrations/integration/wp_optimizer';
    const sec = (id, title, open, tip, ...kids) => {
      const t = h('span', {}, L(title)); if (title.includes('{src}')) p.blocks.push({ update: () => { t.textContent = L(title); } });
      const d = h('details', { class: 'sset', 'data-sec': id, open: SS.get('set.' + id, open) }, h('summary', {}, t, tip ? p.tip(tip) : null), ...kids);
      d.addEventListener('toggle', () => SS.set('set.' + id, d.open));
      return h('div', { class: 'card' }, d);
    };
    const sub = (title, tip) => h('h3', {}, title, tip ? p.tip(tip) : null);
    const setupHint = () => h('div', { class: 'note setup-hint', html: md(T('Set during setup: [Settings → Devices & services → HeishaOpt → Reconfigure](') + cfg + ')') });
    pg.append(h('div', { class: 'note' }, 'Every setting is edited here, except the setup’s choices (shown greyed; changed under Reconfigure). A change to an advanced setting or a schedule reloads HeishaOpt for a few seconds.'),
      sec('mode', 'Mode', true, null, p.settings(null, [{ key: 'mode', dom: 'select', name: 'Mode', tip: '**Off**: does nothing. **Shadow**: only plans and shows what it would do (safe to try). **On**: steers the heat pump through HeishaMon. Also in the top bar.' }].concat(PLAN_ACTION))),
      sec('comfort', 'Comfort', true, null, p.settings(null, COMFORT_ROWS), p.text(() => md(styleNote(p)), 'note')),
      sec('costs', 'Costs and tariff', false, 'The all-in price per kWh = (price + markup + energy tax) × (1 + VAT). With *Price already includes tax and VAT* on, the price sensor\'s price as it is.',
        p.text(() => md(T('**Tariff now**: ') + ((p.ws.tariff || {}).text || T('dynamic tariff'))), 'note'), p.text(() => priceNowText(p.ws.price_now), 'note price-now'),
        p.settings(null, TARIFF_ROWS), p.settings(null, PRICE_ROWS), setupHint()),
      sec('power', 'Power limits', false, () => limitsText(p), p.settings(null, POWER_ROWS),
        sub('Power limit schedules', 'A schedule helper and a kW limit: while the helper is on, the heat pump stays under that limit. Each plan step takes the lowest of the plan\'s limit and the schedules on in that step.'), p.listEditor('schedules')),
      sec('steering', 'Steering (mode on)', false, 'What HeishaOpt may send to the heat pump in mode on. In mode shadow nothing is sent; the Heat pump tab shows what would be.', p.settings(null, STEER_ROWS)),
      sec('hybrid', 'Second heat source: {src}', false, 'A gas boiler, electric element, pellet stove or airco next to the heat pump. Whether it is available now and its fuel price are entities, for automations.',
        p.settings(null, HYBRID_SETUP_ROWS.slice(0, 1).concat([...HYBRID_NOW_ROWS, { section: 'Setup' }, ...HYBRID_SETUP_ROWS.slice(1)].map((r) => ({ ...r, when: hybridOn })))), setupHint()),
      sec('sources', 'Sources and sensors', false, null,
        sub('Sources'), p.sourcesView(),
        sub('Heat pump', 'The Model comes from HeishaMon, unless the setup chose one. Its Frequency limits are drawn under What it learned.'),
        p.settings(null, [{ key: 'hp_model', dom: 'select', name: 'Heat pump Model (auto: from HeishaMon)', tip: 'auto: from HeishaMon; the setup can choose one to override it. Its Frequency limits are drawn under What it learned.' }, { key: 'model', dom: 'sensor', name: 'Model in use' }]),
        p.text(() => md(supportBadge(p).replace(/^ · /, '')), 'note'),
        sub('Other heat sources', 'Heat in the house that HeishaOpt observes but does not steer (a room heater, an airco used on its own, a stove). The plan counts the heat they give now and lets it fade out. A source set to heat only its own room (a stove with the doors shut) is left out while it is on: the heat pump keeps heating the rest of the house.'), p.heatSourcesView(), setupHint()),
      sec('learned', 'Learned values', false, 'Fitted from your own history. A value set here is used at once; the next fit replaces it when *Apply a fit automatically* is on. *Learn now* fits at once.', p.settings(null, LEARN_ACTIONS), p.text(() => activityText(p), 'note'), p.settings(null, LEARNED_ROWS)),
      sec('advanced', 'Advanced', false, 'Settings most installs never change.', p.settings(null, OPTIONS_ROWS), tankSettings(p), guardBox(p), p.settings(null, OPTIONS_ROWS_2),
        sub('HeishaMon', '**Check HeishaMon’s settings**: HeishaOpt works best with *Installer settings* and *Publish rule executions to MQTT* on; it can turn them on (it reads HeishaMon’s settings and sends them back unchanged with only these on; passwords stay as they are). **Install HeishaOpt’s rules**: HeishaOpt reads HeishaMon’s rules first and says what installing does (other rules: backed up, then overwritten); nothing changes before you confirm. Only in mode on: the fallback in the rules steers.'),
        ((p.ws.support || {}).link === 'panaproxy') ? h('div', { class: 'note', html: md(T('Steering through a PanaProxy has no safety net on the heat pump: HeishaOpt can’t install rules on it. The frost valve guard, the alternative-sensor boost and *Stop the water pump between runs (DHW only)* need those rules, so they don’t work.')) }) : null,
        p.settings(null, [{ key: 'frost_valve_guard', dom: 'switch', name: 'Frost valve guard', tip: 'For frost valves on the pipes outside. When the water in the heat pump stands still and cools down to 10 °C, HeishaMon runs the water pump for 2 to 5 minutes, so warm water from the house flows through the outside pipes. The compressor stays off. It is part of HeishaOpt\'s rules on HeishaMon, so it also works when Home Assistant is down, but not in a power cut. After switching this on or off, install the rules again (below).' }]),
        p.heishamonBox(),
        langRow(p)));
  }


  // the panel's language, in this browser: Home Assistant's (the default) or a fixed one; a change reloads the page
  function langRow(p) {
    const own = LS.get('lang', null), sel = h('select', { 'aria-label': 'Language', onchange: (e) => { const v = e.target.value; if (v) LS.set('lang', v); else { try { localStorage.removeItem('heishaopt.lang'); } catch (err) { /* private mode */ } } location.reload(); } },
      h('option', { value: '', selected: !LANGS[own] }, T('As Home Assistant') + ' (' + LANGS[haLang()] + ')'),
      ...Object.entries(LANGS).map(([k, n]) => h('option', { value: k, selected: own === k }, n)));
    return h('div', { class: 'settings' }, h('div', { class: 'srow' }, h('span', { class: 'sname' }, L('Language'), p.tip('The panel\'s language in this browser. *As Home Assistant* follows your profile\'s language (Dutch, German, French, Polish and Danish are translated, other languages show English). Messages from the integration itself stay in English.')), sel));
  }

  // the alternative-sensor boost's defrost guard on HeishaMon (heatpump/defrost_guard.py): status, last check, the rules to paste
  const GUARD_WORDS = { ok: '✅ in place', outdated: '⚠️ outdated', missing: '⛔ missing', unreachable: '⚠️ HeishaMon not reachable', unknown: '❔ not known', unavailable: '⛔ not available for this Model', normal: '✅ not needed' };
  function guardOf(p) { return Object.assign({}, (p.ws || {}).defrost_guard || {}, p.attr('alt_sensor').defrost_guard || {}); }
  function guardText(p) {
    const g = guardOf(p), at = isoS(g.checked_at), off = g.boost_switched_off;
    let s = T('**Defrost guard on HeishaMon:** ') + (GUARD_WORDS[g.status] || g.status || '–') + (at ? T(' · checked ') + tf(at, 'dmhm') + ' (' + ago(at) + ')' : T(' · not checked yet')) + (g.heishamon ? ' · ' + g.heishamon : '');
    if (g.reason && g.status !== 'ok') s += '\n*' + g.reason + '*';
    if (g.refused) s += '\n⛔ ' + g.refused;
    if (off) s += T('\nThe boost was switched off ') + tf(isoS(off.at), 'dmhm') + ': ' + off.why;
    return md(s);
  }
  function guardBox(p) {
    const pre = h('pre', { style: 'max-height:320px;overflow:auto;font-size:12px;white-space:pre' }), sum = h('summary', {}, 'HeishaMon rules to paste');
    const copy = h('button', { class: 'chipbtn', onclick: () => copyText(p, pre.textContent, 'Rules copied') }, 'Copy');
    const det = h('details', { class: 'sub' }, sum, copy, pre);
    let last = null, checked = null;
    p.blocks.push({ update: () => {
      const g = guardOf(p);
      if (g.checked_at && g.checked_at !== checked) { const first = checked === null; checked = g.checked_at; if (!first) p.fetchPanelData(); }
      const r = (p.ws.defrost_guard || {}).rules || null;
      if (r !== last) { last = r; pre.textContent = r || ''; sum.textContent = T('HeishaMon rules to paste') + ((p.ws.defrost_guard || {}).marker ? ' (' + p.ws.defrost_guard.marker + ')' : ''); }
      det.classList.toggle('hide', !r);
    } });
    const gl = h('div', { style: 'display:flex;align-items:flex-start;gap:4px' }, p.text(() => guardText(p), 'note'),
      p.tip('The boost can only be switched on while HeishaMon\'s rules hold HeishaOpt\'s defrost guard for this Model and the offset and slope above (checked, read-only, when switching on, after a start and daily). Paste the rules below into HeishaMon\'s web page → Rules.'));
    p.blocks.push({ update: () => gl.classList.toggle('hide', !altOn(p)) });   // the guard only matters for the alternative-sensor boost
    return h('div', {}, gl, det);
  }

  // ------------------------------------------------------------------ texts (from the YAML dashboard's markdown cards)
  function otherHeatText(p) {
    const src = p.attr('other_heat').sources || [];
    if (!src.length) return '';
    const kinds = { electric: 'electric heater', airco: 'airco', fuel: 'stove / fuel' };
    let s = '**Other heat sources** (observed, not steered):';
    for (const x of src) {
      const f = x.last_fit || {};
      let how;
      if (x.mode === 'measured') how = T('measured: its electricity × ') + (x.kind === 'electric' ? T('COP 1') : T('the airco COP curve') + (x.cop_scale != null ? ' × ' + fx(x.cop_scale, 2) + ' (learned)' : ''));
      else if (x.learned_kw != null) how = T('learned **') + fx(x.learned_kw, 2) + (x.learned_kw_sd != null ? ' ± ' + fx(x.learned_kw_sd, 2) : '') + (x.by_temperature ? T(' kW** when hot, by its temperature') : T(' kW** while on'));
      else how = 'output not learned yet';
      s += '\n- **' + x.name + '** (' + (kinds[x.kind] || x.kind) + '): ' + how + (f.on_hours != null ? T(' · last fit: ') + f.on_hours + ' on-hours' + (f.identified === false ? T(', too few (those hours left out)') : '') : '') +
        T(' · now ') + (x.on ? 'on' : x.on === false ? 'off' : 'unknown') + (x.heat_kw != null && x.heat_kw > 0 ? ', ' + fx(x.heat_kw, 2) + ' kW (' + x.how + ')' : '') + (x.note ? ' · *' + x.note + '*' : '');
    }
    return md(s + T('\nThe plan counts the heat they give now and lets it fade out: as fast as the temperature sensor on it showed, or over about 1.5 h for a stove without one. It does not guess when you will light it.'));
  }
  function limitsText(p) {
    const ga = isoS(p.attr('plan_heat').generated_at);
    const sch = p.attr('power_limit_hz').schedules || [];
    let st = '';
    if (sch.length) {
      st = T('\n**Power limit schedules:** ') + sch.map((x) => x.entity_id + ' ≤ ' + fx(x.kw, 1) + ' kW' + (x.on === true ? T(' (**on now**)') : x.on === false ? T(' (off now)') : '') + (x.note ? ' · *' + x.note + '*' : '')).join('; ') + T('. Each plan step takes the lowest limit of the plan\'s limit and every schedule on in that step (the thick purple line in the graph); live, a schedule counts while it is on.');
      const bl = (p.attr('plan_heat').plan || []).filter((r) => (r.limit_by || []).some((b) => b !== 'plan'));
      if (bl.length) st += T(' In this plan the schedules set the limit from ') + tf(isoS(bl[0].start), 'dhm') + ' (' + fx(bl.length / 4, 1) + T(' h in all).');
    }
    return md(T('Live, the lowest limit is in force: the two settings and the schedules that are on. Not limited: the compressor\'s start, defrosts and hot water. *Power limit for the plan* takes effect with the next plan (within about 15 minutes; the current plan was made at ') + (ga ? tf(ga, 'hm') : '–') + T('). *Power limit now* is applied at once; the heat pump settles under it within a few minutes.') + st);
  }
  function hybridText(p) {
    const src = T(SRC.name), b = p.st(p.E('second_heat_source')) || {}, a = b.attributes || {}, pc = p.attr('plan_cost');
    const shadow = (p.st(p.Ed('mode', 'select')) || {}).state === 'shadow';
    let s = '**' + src + ' ' + (shadow ? T('recommendation (shadow mode)') : T('now')) + ':** ';
    if (b.state === 'on') s += T('{src} heat is planned for this interval').split('{src}').join(I18N.lang === 'de' ? src : src.toLowerCase()) + (a.water_temperature != null ? T(', water ') + a.water_temperature + ' °C' : '') + (a.heat_kw != null ? ', ' + a.heat_kw + ' kW' : '') + (a.next_change ? T(', until ') + tf(isoS(a.next_change), 'hm') : '') + '.';
    else if (b.state === 'off') s += T('no {src} heat is planned for this interval').split('{src}').join(I18N.lang === 'de' ? src : src.toLowerCase()) + ((p.st(p.Ed('hybrid_available', 'switch')) || {}).state === 'off' ? T(' (the source is marked not available now)') : '') + (a.next_change ? T('; next planned at') + ' ' + tf(isoS(a.next_change), 'hm') : T('; none in the rest of the plan')) + '.';
    else s += T('no current recommendation: ') + (a.reason || T('no valid plan yet (check the plan and fit status)')) + '.';
    s += T('\n**Planned per day:** heat pump ') + money(pc.electricity_cost) + ' + ' + (I18N.lang === 'de' ? src : src.toLowerCase()) + ' ' + money(pc.gas_cost) + (SRC.fuel ? ' (' + fx(pc.gas_m3 || 0, 2) + ' ' + SRC.fuel + ')' : '') + ' = ' + money(p.sv(p.E('plan_cost')));
    return md(s);
  }
  function freqText(p) {
    const a = p.attr('water_target'), n1 = (v, d = 1) => fx(num(v), d);
    if (a.control_by !== 'frequency') return md('**No compressor frequency source:** the planned water temperature is sent and the heat pump picks its own compressor speed (measured: 5–8 % more heat than planned above minimum load). Add the HeishaMon compressor frequency as a source to steer the compressor to the planned output.');
    const words = { aimup: '⬆️ Speeding up at this check', aimdown: '⬇️ Slowing down at this check', await: '⏳ Waiting for the next check', fhold: '⏺️ Holding the frequency', minhold: '⏺️ Holding minimum load', start: '▶️ Starting', off: '⏹️ Planned off', none: 'No change' };
    const ck = a.check_clock || {};
    return md(T('**Frequency control:** the compressor is steered to the planned output.\nWanted **') + n1(a.freq_wanted) + T(' Hz** · estimate **') + n1(a.freq_estimate) + ' ± ' + n1(a.freq_estimate_sd) + T(' Hz** · reading ') + n1(a.compressor_freq, 0) + ' Hz' + (a.freq_cap ? T(' · limit ') + n1(a.freq_cap, 0) + ' Hz' : '') +
      '\n' + T(words[a.decision] || a.decision || '') + T(' · water target ') + ((p.st(p.E('water_target')) || {}).state || '–') + ' °C, ' + (p.waterCorr() != null ? p.waterLabel('flow') + ' ' + n1(p.sv(p.E('corrected_flow_temperature'))) + T(' °C (the steering compares the target with the raw HeishaMon outlet, ') + n1(a.outlet) + ' °C)' : T('outlet (raw HeishaMon) ') + n1(a.outlet) + ' °C') + ' · *' + msgT(a.reason || '') + '*' +
      T('\nThe heat pump checks its target once a minute: ') + (ck.known ? T('next check **') + ck.next_check + '** (in ' + ck.seconds_to_check + T(' s), learned from ') + ck.steps_seen + T(' steps') : T('*check moment not known yet* (found from the next step)')) + '.');
  }
  // why the steering is paused, for the Steering chip: which item someone else changed, to what, and until when
  // (heatpump/controller.py _override: that item waits the setting Pause after a change by someone else, 1 h by default)
  function pauseWhy(a, mins) {
    const names = { target: 'Water temperature', alt: 'Alternative outdoor sensor', defrost: 'Defrost', pump: 'Pump', curve: 'Heating curve' };
    const parts = Object.entries(a.paused_until || {}).map(([k, v]) => {
      const e = (a.log || []).find((x) => x.item === k && /someone else/.test(x.action || ''));
      return T(names[k] || k) + (e && e.value != null ? T(' changed by someone else to ') + e.value + (e.ts ? T(' at ') + tf(isoS(e.ts), 'hm') : '') : T(' changed by someone else')) + T(', paused until ') + tf(isoS(v), 'hm');
    });
    return T('Steering: paused') + (parts.length ? ' — ' + parts.join('; ') + T('. Another automation, a HeishaMon rule or a change on the heat pump itself? Then HeishaOpt waits @1 min before it steers that again (Resume steering ends it now).').split('@1').join(String(num(mins) || 60)) : '');
  }
  function steeringText(p) {
    const s = p.st(p.E('steering')) || {}, a = s.attributes || {}, names = { target: 'Water temperature', alt: 'Alternative outdoor sensor', defrost: 'Defrost', pump: 'Pump', curve: 'Heating curve', hp: 'Heat pump', heater: 'Backup heater', tank: 'Hot water', force: 'Hot water', heater_outdoor: 'Backup heater' };
    let t = s.state === 'off' ? T('The optimiser is **off**: it does not plan or send anything.') : s.state === 'shadow' ? T('**Shadow mode:** nothing is sent to the heat pump. The list shows what *would* be sent.')
      : /direct mode/.test(s.state || '') ? T('**Not steering the water temperature:** zone 1 follows the heat pump\'s own heating curve. In that mode the water temperature is a shift of the curve, so HeishaOpt does not send it. Set zone 1 to **direct** mode in the heat pump\'s own settings; HeishaOpt starts steering by itself within a minute.')
      : /room thermostat/.test(s.state || '') ? T('**Not steering the water temperature:** zone 1 runs on a room thermostat. The value HeishaOpt sends would then be the wanted room temperature, so HeishaOpt does not send it. Set zone 1 to **water temperature** and **direct** mode in the heat pump\'s own settings; HeishaOpt starts steering by itself within a minute.')
      : s.state === 'paused' ? T('**Paused:** someone else changed a value, so the optimiser waits.') : T('**Steering is on:** the optimiser sends these values to the heat pump.');
    t += T('\nWater temperature now: **') + ((p.st(p.E('water_target')) || {}).state || '–') + ' °C** (' + msgT(p.attr('water_target').reason || '') + ').';
    for (const [k, v] of Object.entries(a.paused_until || {})) t += '\n⏸️ ' + T(names[k] || k) + T(' paused until ') + tf(isoS(v), 'hm') + '.';
    const log = (a.log || []).slice(0, 10);
    let html = md(t) + '<ul>';
    for (const e of log) html += '<li><b>' + esc(tf(isoS(e.ts), 'dhm')) + '</b> · ' + esc(T(names[e.item] || e.item)) + ': ' + esc(e.item === 'target' && e.action === 'set' ? T('set to ') + Math.round(e.value) + ' °C' : e.item === 'alt' && (e.action === 'on' || e.action === 'off') ? T(e.action === 'on' ? 'switched on' : 'switched off') : e.item === 'pump' && e.action === 'set' ? T('set to ') + e.value : msgT(e.action)) + (e.dry_run ? ' <i>' + esc(T('(dry run)')) + '</i>' : '') + '</li>';
    if (!log.length) html += '<li><i>' + esc(T('Nothing sent yet.')) + '</i></li>';
    return html + '</ul>';
  }
  function sensorsText(p) {
    const fs = p.attr('corrected_flow_rate').flow_sensor || {}, h2 = p.attr('water_loop_model'), wc = h2.water_calibration || {};
    let s = T('**Water sensors:** ') + (wc.note ? msgT(wc.note) : T('no estimate yet')) + (wc.offset_k != null ? ' · ' + (wc.applied ? T('corrected by ') + wc.offset_k + T(' K in the models and the panel (the steering keeps the raw HeishaMon readings)') : T('not corrected (*Correct the water temperatures* is off)')) : '') + (wc.advice ? '\n⚠️ *' + msgT(wc.advice) + '*' : '');
    s += T('\n\n**Flow sensor:** zero offset ') + (fs.zero_offset_lpm != null ? fs.zero_offset_lpm : '–') + ' l/min' + (fs.check_sensor ? T(' ⚠️ *reads flow with the pump off: check the sensor\'s plug and the filter*') : '') + (fs.stale ? T(' · no pump stop measured for a week') : '') + T(' (corrected in every model and the pump steering).');
    const lq = p.ws.liquid;                         // the heating liquid (history/liquid.py): glycol corrects the heat from flow × ΔT
    if (lq) s += T('\n\n**Heating liquid:** ') + (lq.kind === 'glycol' ? T('glycol, ') + lq.glycol_pct + ' %' : T('water'))
      + (lq.from === 'heishamon' ? T(' (HeishaMon TOP107)') : T(' (assumed: no TOP107 reading)'))
      + (lq.kind === 'glycol' && lq.factor != null ? T(': the heat from flow × ΔT is ') + Math.round((1 - lq.factor) * 100) + T(' % lower than it would be with water.') : '.');
    const cn = h2.circuit_now;
    s += T('\n\n**Water loop model:** ') + (h2.status || T('not loaded')) + (cn ? T(' · circuit ') + cn.lpm_per_krpm + T(' l/min per 1000 rpm (') + Math.round(cn.shift * 100) + T(' % vs the fit)') + (cn.changed ? T(' ⚠️ *the circuit changed (a valve, fancoil or bypass?)*') : '') : '') + (h2.inside_envelope === false ? T(' · outside the range it was fitted on') : '');
    const a = p.attr('unit_map');
    s += T('\n\n**Fitted model vs measured:** ') + (a.status || T('not loaded')) + supportBadge(p);
    if (a.now) s += T('\n**Now:** the model expects **') + Math.round(a.now.power_kw * 1000) + ' W** at ' + a.now.hz + T(' Hz for **') + a.now.heat_kw + T(' kW** of heat, measured ') + Math.round(a.now.power_measured_kw * 1000) + ' W at ' + a.now.hz_measured + ' Hz' + (a.now.heat_model_kw != null ? '. ' + T('At the measured frequency the model gives **') + a.now.heat_model_kw + ' ' + T('kW** of heat') : '');
    if (a.last_day) s += T('\n**Last day** (') + a.last_day.minutes + T(' min): electricity by the model ') + a.last_day.power_model_kwh + T(' vs measured ') + a.last_day.power_measured_kwh + T(' kWh · bias ') + a.last_day.bias_pct + ' %' + (a.last_day.heat_bias_pct != null ? ' · ' + T('heat at the measured frequency: bias') + ' ' + a.last_day.heat_bias_pct + ' %' : '');
    return md(s);
  }
  // the Model: supported when the catalogue lists it (sensor.wpo_model)
  function supportBadge(p) {
    const su = p.attr('model').support || {};
    if (!su.model) return '';
    if (!su.supported) return T(' · Model **') + su.model + T('**: **not supported** (no fitted model)') + (su.help_url ? T(' · [supported Models](') + su.help_url + ')' : '');
    const tags = [su.user_validated ? "validated on users' units" : null].filter(Boolean);
    return T(' · Model **') + su.model + T('**: supported') + (tags.length ? ' (' + tags.join(', ') + ')' : '') + (su.model_version ? T(', fitted model ') + su.model_version : '');
  }
  function pv(p, k) { const l = (p.ws.learned || {})[k]; if (typeof l === 'number') return l; const a = p.sv(p.Ed('p_' + k, 'number')); return a != null ? a : p.sv(p.E('fit_' + k)); }
  // the key figures of the fits as tiles, each with its explanation behind the (i)
  function learnedTiles(p) {
    const f = () => p.attr('fit_status'), hb = () => f().heat_balance || null, fv = (v, d, u) => v == null ? '–' : fx(v, d) + ' ' + u;
    const short = () => { const b = hb(); if (!b) return null; const alt = b.short_below_alt_range != null; return alt ? b.short_below_alt : b.short_below; };
    const fe = () => p.E('fit_status');
    // the hot-water tank's model (panel_data "tank", ADR-0012): only with a tank; learning until it has enough runs
    const tk = () => p.ws.tank || null, tkOk = () => !!tk() && !!tk().ok, te = () => p.S('tank_temp');
    // a run as measured (never an assumed frequency): its heat, and its COP and compressor frequency where sourced
    const runText = () => { const r = tk().run_all || {}; if (num(r.heat_kw) == null) return '';
      return T(' A run gives the tank about ') + fx(r.heat_kw, 1) + ' kW' + (num(r.cop) != null ? ' (COP ' + fx(r.cop, 1) + ')' : '') + (num(r.hz) != null ? ', ' + fx(r.hz, 0) + ' Hz' : '') + '.'
        + (num(tk().end_max) != null ? T(' Runs learned up to ') + fx(tk().end_max, 0) + T(' °C; above it the plan estimates the standing loss and the electricity (Tank preloading).') : ''); };
    const peak = () => { const u = tk().use_h || []; let b = 0; for (let i = 1; i < u.length; i++) if (u[i] > u[b]) b = i; return b; };
    return [
      { label: 'Last fit', icon: 'mdi:chart-bell-curve', value: () => ((p.st(fe()) || {}).state || '–') + (f().fitted_at ? ' · ' + ago(isoS(f().fitted_at)) : ''), eid: fe,
        tip: () => md(T('The last fit of the House and Water loop models from your history: ') + ((p.st(fe()) || {}).state || '–') + (f().fitted_at ? ', ' + ago(isoS(f().fitted_at)) : '') + ' (' + (f().hours_house || '–') + T(' hours of data).') + (f().message ? '\n*' + fitT(f().message) + '*' : '') + (pv(p, 'heat_loss') == null ? T('\nNo learned house values yet (they appear after the first fit).') : '')) },
      { label: 'Model error (24 h)', icon: 'mdi:target', value: () => fmtU(p.sv(p.E('fit_rmse')), 'K'), eid: () => p.E('fit_rmse'),
        tip: 'How far the House model is typically off over 24 h: the room simulated freely from the measured heat and weather, against the room sensor, after each fit.' },
      { label: 'Model bias', icon: 'mdi:tune-variant', value: () => fmtU(p.sv(p.E('model_bias')), 'kW'), eid: () => p.E('model_bias'),
        tip: 'The heat (kW) the plan adds to the House model now, so that it follows the room (0: the model is right).' },
      { label: 'Heat loss', icon: 'mdi:home-export-outline', value: () => fv(pv(p, 'heat_loss'), 3, 'kW/K'), eid: fe,
        tip: () => { const hl = pv(p, 'heat_loss'); return md(T('The heat the house loses per °C between inside and outside') + (hl == null ? '.' : T(': about **') + fx(hl * 21, 1) + T(' kW** at 0 °C outside and 21 °C inside.'))); } },
      { label: 'Stored warmth', icon: 'mdi:wall', value: () => { const c = pv(p, 'thermal_mass'); return fv(c == null ? null : c + (num(p.ws.walls) || 0), 1, 'kWh/K'); }, eid: fe,
        tip: () => { const c = pv(p, 'thermal_mass'), w = num(p.ws.walls); return md(T('The heat the whole house stores per °C') + (c == null || !w ? '.' : T(': about **') + fx(c, 1) + T(' kWh** in the room air and furnishings, and about **') + fx(w, 1) + T(' kWh** in the walls and floors, which warm up and cool down much more slowly.'))); } },
      { label: 'People and appliances', icon: 'mdi:account-group', value: () => fv(pv(p, 'internal_heat_gain'), 2, 'kW'), eid: fe,
        tip: 'The heat people, appliances and lights add on average (the Internal heat gain of the House model).' },
      { label: 'Falls short below (typical day)', icon: 'mdi:snowflake-alert', value: () => { const b = hb(); if (!b) return '–'; const sb = short(); return sb == null ? 'never' : fx(sb, 0) + ' °C'; }, eid: fe,
        tip: () => balanceText(p) },
      { label: 'Emitters max', icon: 'mdi:radiator', when: () => !!hb() && hb().radiators_kw != null, value: () => fx(hb().radiators_kw, 1) + ' kW at ' + Math.round(hb().flow_max) + ' °C', eid: fe,
        tip: () => md(T('The most the emitters (radiators, underfloor heating, fancoils) give the house at the highest flow temperature (*Max flow temperature*, ') + Math.round(hb().flow_max) + T(' °C) with the room at ') + hb().target + T(' °C, from the Water loop model\'s emitter law.')) },
      { label: 'After a start', icon: 'mdi:rocket-launch-outline', when: () => !!(f().start_profile || []).length, value: () => f().start_profile.slice(0, 2).map((x) => x.minute + '′ ' + Math.round(x.heat * 100) + ' %').join(' · '), eid: fe,
        tip: () => md(T('The share of full heat in the minutes after a compressor start: ') + f().start_profile.map((x) => x.minute + '′ ' + Math.round(x.heat * 100) + ' %').join(' · ') + '.') },
      { label: 'Heat pump data', icon: 'mdi:heat-pump-outline', when: () => !!p.attr('unit_map').unit_map, value: () => { const u = p.attr('unit_map').unit_map; return u.source ? (u.model_version || T('fitted model')) : T('no fitted model'); }, eid: () => p.E('unit_map'),
        tip: () => unitMapText(p) },
      { label: 'Other heat sources', icon: 'mdi:fireplace', when: () => (p.attr('other_heat').sources || []).length > 0, value: () => (p.attr('other_heat').sources || []).map((x) => x.name).join(', '), eid: () => p.E('other_heat'),
        tip: () => otherHeatText(p) },
      { label: 'Hot-water tank', icon: 'mdi:water-boiler', when: () => !!tk() && !tk().ok, value: () => T('Learning'), eid: te,
        tip: () => md(T('The tank model is learned from the tank temperature and the hot water heat power in the 5-minute history, after a few Tank runs: ') + (tk().why || '–') + '.') },
      { label: 'Tank standing loss', icon: 'mdi:water-thermometer-outline', when: tkOk, value: () => fv(tk().loss_k, 2, 'K/h'), eid: te,
        tip: 'How fast the hot-water tank cools without use (its standing loss), from the quietest hours of the day.' },
      { label: 'Tank daily use', icon: 'mdi:shower-head', when: tkOk, value: () => fv(tk().use_k_day, 1, 'K/day'), eid: te,
        tip: () => md(T('How much the hot water used (showers, taps) cools the tank over a day, on top of the standing loss; the most around **') + peak() + ':00**.') },
      { label: 'Tank heat capacity', icon: 'mdi:water-boiler', when: tkOk, value: () => fv(tk().capacity, 2, 'kWh/K'), eid: te,
        tip: () => md(T('The heat per °C of tank temperature, from ') + tk().runs + T(' Tank runs: about **') + Math.round(tk().capacity / 0.001163) + T(' litres** of water.') + runText()) },
    ];
  }
  // the heat pump's numbers: the fitted model (models/fitted_unit.py)
  function unitMapText(p) {
    const a = p.attr('unit_map'), u = a.unit_map;
    if (!u) return '';
    const src = u.source ? T('the fitted model of ') + (a.model || T('this Model')) + (u.model_version ? ' (' + u.model_version + ')' : '')
      : T('no fitted model: ') + (u.note || T('not supported')) + T(' (no plan)');
    return md(T('Heat per Hz, COP, lowest and highest output come from ') + src + '.');
  }
  function balanceText(p) {
    const hb = p.attr('fit_status').heat_balance; if (!hb) return md('*No fit yet.*');
    const alt = hb.short_below_alt_range != null, sb = alt ? hb.short_below_alt : hb.short_below, rg = alt ? hb.short_below_alt_range : hb.short_below_range;
    let s = T('Over a day at ') + hb.target + ' °C' + (alt ? T(', with the alternative outdoor sensor') : '') + ': ';
    s += sb != null ? T('the heat pump falls short below **') + sb + T(' °C** outdoors on a typical day') + (rg ? ' (' + rg[1] + T(' °C on a windy grey day, ') + (rg[0] != null ? rg[0] + ' °C' : 'never') + T(' on a calm sunny day)') : '') + (alt && hb.short_below != null ? T('; without the alternative sensor below ') + hb.short_below + ' °C' : '') + '.' : T('the heat pump keeps up at every outdoor temperature down to −30 °C.');
    s += T(' (Typical day: no sun, ') + Math.round(hb.wind_kmh[0]) + T(' km/h wind; the band runs from a calm day with ') + Math.round(hb.sun_wm2 || 80) + T(' W/m² sun to ') + Math.round(hb.wind_kmh[1]) + T(' km/h wind without sun.)');
    const hp = hb.short_below_hp;            // the heat pump alone: the water's maximum is what falls short first
    if (sb != null && hp !== undefined && (hp == null || hp < sb - 0.05)) s += T(' The limit is *Max flow temperature* (') + Math.round(hb.flow_max) + T(' °C): with hotter water the heat pump itself ') + (hp == null ? T('keeps up at every outdoor temperature down to −30 °C') : T('keeps up to ') + hp + ' °C') + T('. Raise it only if your floor or radiators allow it.');
    if (hb.radiators_kw != null && sb != null) s += T(' The emitters give at most ') + hb.radiators_kw + ' kW at ' + Math.round(hb.flow_max) + T(' °C water.');
    return md(s);
  }
  function maxRoomText(p) {
    const hb = p.attr('fit_status').heat_balance; if (!hb || !hb.max_room) return '';
    const at = (t) => hb.max_room.find((x) => x[0] === t); const m0 = at(0), mr = at(-10); if (!m0 || !mr) return '';
    const c25 = (v) => v < 25 ? v : '25+';
    let s = T('The warmest room temperature the heat pump holds as a 24 h average') + (hb.short_below_alt_range != null ? T(' (with the alternative outdoor sensor)') : '') + T(': at 0 °C outside about **') + c25(m0[1]) + T(' °C** on a typical day, at −10 °C about **') + mr[1] + ' °C** (' + mr[2] + T(' °C windy and grey, ') + c25(mr[3]) + T(' °C calm and sunny). Limited by the heat pump\'s maximum at the flow temperature it then needs, and by the emitters at ') + Math.round(hb.flow_max) + T(' °C water.');
    if (hb.climate) {
      let typ = 0, worst = 0;
      for (const c of hb.climate) { const m = at(c[0]); if (m && c[1]) { if (m[1] < hb.target) typ += c[1]; if (m[2] < hb.target) worst += c[1]; } }
      s += T(' Here, over the last ') + Math.round(hb.climate_years) + T(' years, about **') + Math.round(typ) + T(' days a year** were cold enough that it cannot hold ') + hb.target + T(' °C on a typical day (') + Math.round(worst) + T(' if every day were windy and grey).');
    }
    return md(s);
  }
  function activityText(p) {
    const at = p.attr('activity'), a = at.fit || {}, c = at.pump_calibration || {};
    let s = a.state === 'running' ? T('**Learning…** since ') + tf(isoS(a.started), 'hm') + T('; a second press is refused until it is done.') : a.finished ? T('Last learned ') + tf(isoS(a.finished), 'dmhm') + ' in ' + Math.round(a.duration_s || 0) + ' s: ' + String(a.result || '').slice(0, 120) : '';
    const nostat = /no statistics for: ([^;]+)/.exec(String(a.result || '') + ' ' + String((p.attr('fit_status') || {}).message || ''));
    if (nostat) s += T('\n**⚠ No history for: **') + nostat[1].trim() + T('. Home Assistant keeps no statistics for these sensors, so HeishaOpt cannot learn from them. See Settings → Repairs for the fix.');
    if (c.state === 'running') s += T('\n**Pump calibration running:** ') + c.message; else if (c.state === 'requested') s += T('\n**Pump calibration requested:** ') + c.message; else if (c.message) s += T('\nPump calibration: ') + msgT(c.message);
    return md(s);
  }

  // ------------------------------------------------------------------ x–y graphs
  const logDays = { distr: 3, log: 10, range: () => [0.1, 10] };
  const daysAxis = (u, vals) => vals.map((v) => v < 1 ? fx(v, 1) : fx(v, 0));
  function climate(hb, x) {
    if (!hb.climate) return null; const d = Object.fromEntries(hb.climate.map((c) => [c[0], c[1]])), g = (t) => d[t] || 0;
    return x.map((t) => { const v = 0.25 * g(t - 1) + 0.5 * g(t) + 0.25 * g(t + 1); return v > 0 ? clamp(v, 0.1, 10) : null; });
  }
  const HEAT_DEMAND = { title: 'Heat demand per day vs the most it can give (kW)', h: 240, empty: 'No fit yet.',
    note: 'Per outdoor temperature (daily mean). Red: the heat the house needs at the thermostat setting, the band from a calm sunny day to a windy grey one. Blue: the most the heat pump gives (Frequency limits, at the flow temperature needed). Shaded blue: where it falls short. Green (right axis, log): how many days a year have this outdoor temperature here.',
    data: (p) => {
      const hb = p.attr('fit_status').heat_balance; if (!hb || !hb.points) return null;
      const pts = hb.points.filter((q) => q[0] >= -15 && q[0] <= 15), x = pts.map((q) => q[0]);
      const alt = hb.short_below_alt_range != null || pts.some((q) => q[4] != null), k = alt ? 4 : 3;
      const r = alt ? hb.short_below_alt_range : hb.short_below_range, sb = alt ? hb.short_below_alt : hb.short_below;
      const series = [
        { label: 'Heat demand, windy and grey', unit: 'kW', color: '#d64545', width: 1, values: pts.map((q) => q[2]) },
        { label: 'Heat demand, calm and sunny', unit: 'kW', color: '#d64545', width: 1, values: pts.map((q) => q[5]) },
        { label: 'Heat demand, typical day', unit: 'kW', color: '#d64545', width: 2.5, values: pts.map((q) => q[1]) },
        { label: 'Most it can give', unit: 'kW', color: PAL.plan, width: 2.5, values: pts.map((q) => q[k]) },
      ];
      if (alt) series.push({ label: 'Most without the alt. sensor (not in use)', unit: 'kW', color: p.theme.meas, dash: [5, 4], width: 1.5, values: pts.map((q) => q[3]) });
      if (hb.radiators_kw != null) series.push({ label: 'Emitters at max water temperature', unit: 'kW', color: p.theme.meas, dash: [2, 3], width: 1.5, values: x.map(() => hb.radiators_kw) });
      const cl = climate(hb, x); if (cl) series.push({ label: 'Days a year at this outdoor temperature', unit: 'days', color: PAL.wanted, width: 1.5, values: cl, fmt: (v) => fx(v, 1) + ' d' });
      return { x, xLabel: 'Outdoor', xAxis: 'Outdoor temperature (°C)', xFmt: (v) => fx(v, 0) + ' °C', series, units: ['kW'].concat(cl ? ['days'] : []), bands: [[0, 1, '#d64545', 0.15]],
        scales: { kW: { range: (u, a, b) => [0, Math.max(4, b * 1.05)] }, days: logDays }, axisValues: { days: daysAxis }, axisLabels: { days: 'days a year' },
        under: (u) => { const ctx = u.ctx, { top, height } = u.bbox, fill = (a, b, al) => { if (a == null || b == null || b <= a) return; const xa = u.valToPos(a, 'x', true), xb = u.valToPos(b, 'x', true); ctx.fillStyle = 'rgba(0,114,178,' + al + ')'; ctx.fillRect(xa, top, xb - xa, height); };
          const lo = x[0]; if (r && r[0] != null) fill(lo, r[0], 0.22); if (sb != null) fill(r && r[0] != null ? r[0] : lo, sb, 0.14); if (r && r[1] != null) fill(sb != null ? sb : (r[0] != null ? r[0] : lo), r[1], 0.07); } };
    } };
  const MAX_ROOM = { title: 'Warmest room it can hold over a day (°C)', h: 240, empty: 'No fit yet.',
    note: 'Blue: the 24 h mean room temperature the heat pump can hold, the band from a windy grey day to a calm sunny one (capped at 25 °C). Dashed: the thermostat setting now. Green (right axis, log): days a year at this outdoor temperature.',
    data: (p) => {
      const hb = p.attr('fit_status').heat_balance; if (!hb || !hb.max_room) return null;
      const pts = hb.max_room.filter((q) => q[0] >= -15 && q[0] <= 15), x = pts.map((q) => q[0]), c = (v) => v == null ? null : Math.min(25, v), tgt = p.sv(p.Ed('target_temp', 'number'));
      const series = [{ label: 'Windy grey day', unit: '°C', color: PAL.plan, width: 1, values: pts.map((q) => c(q[2])) }, { label: 'Calm sunny day', unit: '°C', color: PAL.plan, width: 1, values: pts.map((q) => c(q[3])) },
        { label: 'Typical day', unit: '°C', color: PAL.plan, width: 2.5, values: pts.map((q) => c(q[1])) }];
      if (tgt != null) series.push({ label: 'Thermostat setting now', unit: '°C', color: p.theme.meas, dash: [5, 4], width: 1.5, values: x.map(() => tgt) });
      const cl = climate(hb, x); if (cl) series.push({ label: 'Days a year at this outdoor temperature', unit: 'days', color: PAL.wanted, width: 1.5, values: cl, fmt: (v) => fx(v, 1) + ' d' });
      return { x, xLabel: 'Outdoor', xAxis: 'Outdoor temperature (°C)', xFmt: (v) => fx(v, 0) + ' °C', series, units: ['°C'].concat(cl ? ['days'] : []), bands: [[1, 0, PAL.plan, 0.15]],
        scales: { '°C': { range: () => [15, 25] }, days: logDays }, axisValues: { days: daysAxis }, axisLabels: { days: 'days a year' } };
    } };
  async function hourly(p, refs, days) {           // hourly statistics of several entities over the last days, by hour
    // a ref may be a list [own corrected, fallback]: per hour the first that has a value (e.g. the corrected flow
    // temperature, and the raw reading for hours before that sensor existed)
    const n = nowS(), t0 = Math.floor((n - days * D) / H) * H, ids = refs.flat().map((r) => p.resolve(r)).filter(Boolean);
    await p.store.stats(ids, t0, n, 'hour');
    const by = new Map();
    refs.forEach((rr, k) => { for (const r of (Array.isArray(rr) ? rr : [rr]).slice().reverse()) {
      const e = p.resolve(r); if (!e) continue; const st = p.st(e), u = st && st.attributes ? st.attributes.unit_of_measurement : '';
      for (const row of p.store.stat(e, 'hour')) { if (row[0] < t0 || row[1] == null && row[4] == null) continue; if (!by.has(row[0])) by.set(row[0], new Array(refs.length).fill(null)); by.get(row[0])[k] = { mean: row[1], max: row[2], change: row[4], unit: u }; } } });
    return [...by.entries()].sort((a, b) => a[0] - b[0]);
  }
  const kwOf = (c) => c == null ? null : isEnergy(c.unit) ? (c.change == null ? null : c.change * energyToKwh(c.unit)) : (c.mean == null ? null : c.mean * convFactor(c.unit, 'kW'));
  // the emitter law and the water above the store as the plan uses them (the learned values in use, not the Water loop
  // model's own fit: the start of the fit together with the house, with another n)
  const emitterLaw = (p) => ({ u: pv(p, 'emitter_u'), n: pv(p, 'emitter_n'), res: pv(p, 'water_resistance') || 0 });
  // the water's mean over the room (K) at which the house gets q kW steadily
  const waterOver = (q, { u, n, res }) => Math.pow(q / Math.max(1e-6, u), 1 / Math.max(0.5, n)) + res * q;
  function neededFlow(t, hl, gain, room, law, lpm) {
    const q = hl * (room - t) - gain; if (q <= 0) return room;
    return room + waterOver(q, law) + (lpm > 0 ? q / (4.186 / 60 * lpm) / 2 : 0);
  }
  // the outdoor axis of the x-y graphs: the air at the outdoor unit (corrected)
  const outAxis = () => 'Outdoor air at the unit (°C)';
  // the water axis follows the curves and points: whole 5 °C around them, at least 10 °C high
  const curveRange = (a, b) => { const lo = Math.floor(a / 5) * 5; return [lo, Math.max(lo + 10, Math.ceil((b + 0.5) / 5) * 5)]; };
  const HEAT_CURVE = { title: 'Heating curve (flow temperature per outdoor temperature)', h: 240, empty: 'No House model or heating curve yet.',
    note: 'Purple: the heat pump\'s own heating curve now (HeishaMon). Blue: the curve HeishaOpt computes from the House model (written after each fit in mode on, with *Set the heating curve*), on the heat pump\'s raw scale: the needed flow + the water sensors\' offset. Green dashed: the flow temperature the house needs in steady state at the thermostat setting. Points: measured hourly flow temperature while heating (last 30 days; corrected for the sensors\' offset, raw HeishaMon before the corrected sensor existed) against the air at the outdoor unit (corrected), coloured by compressor frequency (dark: low, yellow: high). The heat pump holds its curve by its own raw reading, so the corrected points sit the sensors\' offset below it.',
    data: async (p) => {
      const hp = {}; for (const k of ['outside_low', 'target_low', 'outside_high', 'target_high']) {
        const eid = Object.keys(p._hass.states).find((e) => e.startsWith('number.') && e.endsWith('z1_heat_curve_' + k + '_temp')); hp[k] = eid ? p.sv(eid) : null; }
      // HeishaMon's four values oriented as the heat pump and the fallback rules read them, whatever their names say
      // (#52): the higher water temperature at the lower outdoor temperature
      const curveVal = (c, t) => { const tc = Math.min(c.outside_low, c.outside_high), tw = Math.max(c.outside_low, c.outside_high),
        wc = Math.max(c.target_low, c.target_high), ww = Math.min(c.target_low, c.target_high);
        return t <= tc || tw <= tc ? wc : t >= tw ? ww : wc + (ww - wc) * (t - tc) / (tw - tc); };
      const hc = (p.attr('heat_curve') || {}).curve, info = p.attr('heat_curve') || {};
      const hl = pv(p, 'heat_loss'), gain = pv(p, 'internal_heat_gain') || 0, law = emitterLaw(p);
      const room = p.sv(p.Ed('target_temp', 'number')) || 21, lpm = num(info.flow_lpm) || 12;
      const grid = []; for (let t = -15; t <= 20; t += 1) grid.push(t);
      const sets = [], series = [];
      if (hp.outside_low != null && hp.target_low != null && hp.outside_high != null && hp.target_high != null) { sets.push(grid.map((t) => [t, curveVal(hp, t)])); series.push({ label: 'Heat pump curve now', unit: '°C', color: '#6250d6', width: 2 }); }
      if (hc) { sets.push(grid.map((t) => [t, curveVal(hc, t)])); series.push({ label: 'HeishaOpt curve (House model, for the raw reading)', unit: '°C', color: PAL.plan, width: 2.5 }); }
      if (hl && law.u && law.n) { sets.push(grid.map((t) => [t, neededFlow(t, hl, gain, room, law, lpm)]).filter((q) => q[1] <= 60)); series.push({ label: 'Needed (steady state)', unit: '°C', color: PAL.wanted, dash: [5, 4], width: 2 }); }
      const rows = await hourly(p, ['E:outdoor_air', ['E:corrected_flow_temperature', 'S:outlet'], 'S:compressor_freq', 'E:house_heat_power', 'E:hot_water_heat_power'], 30);
      const meas = rows.filter(([, c]) => c[0] && c[1] && c[0].mean != null && c[1].mean != null && (c[3] ? (c[3].mean || 0) > 0.3 : c[2] && c[2].mean > 5) && !(c[4] && c[4].mean > 0.05))
        .map(([, c]) => [c[0].mean, c[1].mean, ramp(c[2] ? c[2].mean : null, ...hzRange(p))]);
      if (meas.length) { sets.push(meas); series.push({ label: 'Measured flow (hourly)', unit: '°C', color: p.theme.meas, points: true, size: 2.5 }); }
      if (!series.length) return null;
      const m = xyMerge(sets); series.forEach((s, i) => { s.values = m.ys[i]; if (s.points) s.colors = m.cs[i]; s.spanGaps = !s.points; });
      return { x: m.x, xLabel: 'Outdoor', xAxis: outAxis(p), xFmt: (v) => fx(v, 1) + ' °C', series, units: ['°C'], scales: { '°C': { range: (uu, a, b) => curveRange(a, b) } } };
    } };
  const WATER_LOOP = { title: 'Water loop model: emitter output vs water − room (kW)', h: 240, empty: 'No Water loop model fit yet.',
    note: 'Line: how much warmer than the room the water must be for a steady heat Q, as the plan uses it: ΔT = (Q / U)^(1/n) + resistance × Q, ΔT = the water\'s mean temperature − the room. Points: measured hourly House heat power (corrected flow × corrected ΔT) while heating steadily (last 30 days, corrected water temperatures), coloured by the air at the outdoor unit (corrected; dark: cold, yellow: mild).',
    data: async (p) => {
      const law = emitterLaw(p);
      const sets = [], series = [];
      const rows = await hourly(p, ['E:corrected_flow_temperature', 'E:corrected_return_temperature', 'S:room', 'E:house_heat_power', 'E:hot_water_heat_power', 'E:outdoor_air'], 30);
      const meas = rows.filter(([, c]) => c[0] && c[1] && c[2] && c[3] && c[0].mean != null && c[1].mean != null && c[2].mean != null && c[3].mean > 0.3 && !(c[4] && c[4].mean > 0.05))
        .map(([, c]) => [(c[0].mean + c[1].mean) / 2 - c[2].mean, kwOf(c[3]), ramp(c[5] ? c[5].mean : null, -5, 15)]).filter((q) => q[0] > 0 && q[0] < 40);
      // the line to a fifth past the highest reading, at least 10 K: a floor's 3 K drowned in a fixed 30 K (23 Dec 2026)
      const end = meas.length ? Math.max(10, Math.ceil(1.2 * Math.max(...meas.map((q) => q[0])))) : 30;
      if (p.attr('water_loop_model').fitted_at && law.u && law.n) {
        const line = [[0, 0]]; for (let q = 0.1; q <= 40 && waterOver(q, law) <= end; q += 0.1) line.push([waterOver(q, law), q]);
        sets.push(line); series.push({ label: T('Water loop model in use (U ') + fx(law.u, 3) + ', n ' + fx(law.n, 2) + ')', unit: 'kW', color: PAL.plan, width: 2.5 }); }
      if (meas.length) { sets.push(meas); series.push({ label: 'Measured (hourly)', unit: 'kW', color: p.theme.meas, points: true, size: 2.5 }); }
      if (!series.length) return null;
      const m = xyMerge(sets); series.forEach((s, i) => { s.values = m.ys[i]; if (s.points) s.colors = m.cs[i]; s.spanGaps = !s.points; });
      return { x: m.x, xLabel: 'ΔT', xAxis: 'Water mean − room (K)', xFmt: (v) => fx(v, 1) + ' K', series, units: ['kW'], scales: { kW: { range: (uu, a, b) => [0, Math.max(2, b * 1.05)] } } };
    } };
  // the pump calibration (heatpump/pump_live.py, sensor.wpo_pump: points [duty, rpm, l/min, W] and curve_line
  // [[l/min, W]]): the whole unit with the compressor off, as measured; with the hours the pump ran alone
  const NO_PUMP_CAL = 'No pump calibration yet: Settings → Advanced → Pump → Calibrate the pump.';
  const pumpCal = (p) => { const a = p.attr('pump'); return (a.points || []).length ? a : null; };
  function pumpCalText(p) {
    const a = pumpCal(p); if (!a) return '';
    const at = isoS(a.calibrated), basis = (a.electricity || {}).basis;
    return md(T('**Calibrated** ') + (at ? tf(at, 'dmhm') + ' (' + ago(at) + ')' : '–') + ', ' + a.points.length + T(' points') + (a.aux_w != null ? T('; besides the pump the unit drew ') + fx(a.aux_w, 0) + T(' W then') : '') + '.' +
      (basis ? T(' The pump\'s share of the electricity now comes from: ') + (basis === 'calibration' ? T('this curve') : basis === 'history' ? T('the hours the pump ran alone') : T('nothing yet')) + '.' : ''));
  }
  const PUMP_CURVE = { title: 'Pump: flow against power', h: 240, empty: 'No pump measurements yet.',
    note: 'The pump calibration (*Calibrate the pump*, mode on) steps the pump\'s maximum duty through about ten values while the compressor is off and measures the speed and the flow at each (about a minute each: too short for an electricity meter, so the power curve stays the one an earlier calibration measured, else the history fit gives the pump\'s electricity). Points: those measurements, coloured by the duty (dark: low, yellow: high); line: the curve fitted to them (power rises with the speed cubed). HeishaOpt uses it to choose the duty for the flow the plan wants (*Steer the pump duty*) and to count the pump\'s share of the electricity. Grey: hours in the last 30 days with the pump running and the compressor off. The power is the whole unit\'s with the compressor off, as the calibration measured it.',
    tipExtra: (p) => { const t = pumpCalText(p); return t ? '<hr>' + t : ''; },
    data: async (p) => {
      const a = p.attr('pump'), pts = (a.points || []).filter((q) => num(q[2]) != null && num(q[3]) != null), line = (a.curve_line || []).filter((q) => num(q[0]) != null && num(q[1]) != null);
      const sets = [], series = [];
      if (line.length) { sets.push(line.map((q) => [q[0], q[1]])); series.push({ label: 'Calibrated curve', unit: 'W', color: PAL.plan, width: 2 }); }
      if (pts.length) { const d = pts.map((q) => q[0]), lo = Math.min(...d), hi = Math.max(...d);
        sets.push(pts.map((q) => [q[2], q[3], ramp(q[0], lo, hi === lo ? lo + 1 : hi)])); series.push({ label: 'Calibration (by duty)', unit: 'W', color: PAL.plan, points: true, size: 4 }); }
      const rows = await hourly(p, [['E:corrected_flow_rate', 'S:pump_flow'], 'S:elec_power', 'S:compressor_freq', 'E:hot_water_heat_power'], 30);
      const meas = rows.filter(([, c]) => c[0] && c[0].mean > 3 && c[1] && c[2] && c[2].max != null && c[2].max <= 0 && !(c[3] && c[3].mean > 0.05))
        .map(([, c]) => [c[0].mean, kwOf(c[1]) * 1000]).filter((q) => q[1] > 0 && q[1] < 500);
      if (meas.length) { sets.push(meas); series.push({ label: 'Pump running, compressor off (hourly)', unit: 'W', color: p.theme.meas, points: true, size: 2.5 }); }
      if (!series.length) return null;
      const m = xyMerge(sets); series.forEach((sr, i) => { sr.values = m.ys[i]; if (sr.points) sr.colors = m.cs[i]; sr.spanGaps = !sr.points; });
      return { x: m.x, xLabel: 'Pump flow', xAxis: 'Pump flow (l/min)', xFmt: (v) => fx(v, 1) + ' l/min', series, units: ['W'], scales: { W: { range: (uu, lo, hi) => [0, Math.max(20, hi * 1.1)] } } };
    } };
  // the unit's frequency steps go by its own outdoor reading; with the alternative sensor on it reads
  // T + offset + slope·T (lower), so a step holds up to a warmer real air: T = (reading − offset) / (1 + slope)
  function altReading(p) {
    const ar = p.attr('model').alt_reading || {}, n = (k, d) => { const v = k.startsWith('p_') ? pv(p, k.slice(2)) : num(p.setting(k, 'number')); return v == null ? d : v; };   // Configure / learned values since step 8
    const a = num(ar.offset_k) != null ? num(ar.offset_k) : n('alt_offset_k', null), b = num(ar.slope) != null ? num(ar.slope) : n('alt_slope', null);
    const off = num(ar.reading_offset_off) != null ? num(ar.reading_offset_off) : n('p_air_offset', 0);
    return { a, b, off, available: ar.available !== false, state: ar.state || null,
      airAt: (reading) => 1 + b === 0 ? null : (reading - a) / (1 + b) + off,       // the air at the unit behind a reading with the sensor on
      shift: (air) => a + b * (air - off) - off };                                  // reading − air with the sensor on
  }
  const FREQ_LIMITS = { title: 'Frequency limits per outdoor air (Hz)', h: 240, empty: 'No Frequency limits known for this Model.',
    note: 'The heat pump limits its frequency by its own outdoor reading. With the alternative outdoor sensor on, that reading is lower than the air (reading = T + offset + slope·T, settings *Alternative sensor: offset* and *slope*), so the same step holds up to warmer air. Everything here is drawn against the real air at the unit. Grey steps: the frequency steps without the sensor (reading ≈ the air); orange dashed: the same steps with the sensor on, at the air where its reading crosses each step. From the Reference table (by the reading, sensor off): maximum (blue), minimum (orange) and Minimum stable frequency (dashed); the dot colour says where a value came from (dark: Model file, blue-green: Series file, yellow: interpolated). They come only from the table shipped with HeishaOpt; the points below never change them (share them with *Share heat pump data*). Points: the highest frequency measured per hour (last 30 days), grey with the sensor off, orange with it on (judged per hour from the unit\'s reading against the air; no reading: counted as off).',
    data: async (p) => {
      const a = p.attr('model'), lim = a.frequency_limits || [], steps = a.frequency_steps || [], alt = altReading(p);
      const sets = [], series = [];
      if (lim.length) {
        const by = (k) => lim.filter((r) => r[k] != null).map((r) => [r.outdoor_c, r[k]]);
        sets.push(by('max_hz')); series.push({ label: 'Maximum', unit: 'Hz', color: PAL.plan, width: 2.5 });
        sets.push(by('min_hz')); series.push({ label: 'Minimum', unit: 'Hz', color: PAL.low, width: 2 });
        sets.push(by('min_stable_hz')); series.push({ label: 'Minimum stable frequency', unit: 'Hz', color: PAL.low, dash: [5, 4], width: 1.5 });
        const oc = { model: VIRIDIS[0], series: VIRIDIS[2] };
        sets.push(lim.filter((r) => r.max_hz != null).map((r) => [r.outdoor_c, r.max_hz, oc[String((r.origin && typeof r.origin === 'object' ? r.origin.max_hz : r.origin) || '').split(/[ :]/)[0]] || '#888'])); series.push({ label: 'Origin (maximum)', unit: 'Hz', color: '#888', points: true, size: 4, opacity: 1 });
      }
      if (steps.length) {
        const line = (toAir) => { const pts = []; let lo = -25;
          for (const s of steps) { const hi = s.reading_up_to == null ? 25 : Math.min(25, toAir(s.reading_up_to)); if (hi > lo) pts.push([lo, s.max_hz], [hi - 0.01, s.max_hz]); lo = Math.max(lo, hi); }
          return pts; };
        sets.push(line((r) => r)); series.push({ label: 'Steps without the alternative sensor', unit: 'Hz', color: p.theme.meas, width: 1.5 });
        if (alt.available && alt.airAt(0) != null) { sets.push(line(alt.airAt)); series.push({ label: 'Steps with the alternative sensor on', unit: 'Hz', color: PAL.cap, dash: [6, 3], width: 1.5 }); }
      }
      const rows = await hourly(p, ['E:outdoor_air', 'S:compressor_freq', 'S:outdoor_hp'], 30);
      const off = [], on = [];
      for (const [, c] of rows) {
        if (!c[0] || !c[1] || c[0].mean == null || !(c[1].max > 0)) continue;
        const air = c[0].mean, rd = c[2] ? c[2].mean : null;
        (rd != null && rd - air < alt.shift(air) / 2 ? on : off).push([air, c[1].max]);  // nearer the sensor-on shift than 0: on
      }
      if (off.length) { sets.push(off); series.push({ label: 'Highest per hour, sensor off', unit: 'Hz', color: p.theme.measLight, points: true, size: 2 }); }
      if (on.length) { sets.push(on); series.push({ label: 'Highest per hour, alternative sensor on', unit: 'Hz', color: PAL.cap, points: true, size: 2.5 }); }
      if (!series.length) return null;
      const m = xyMerge(sets); series.forEach((s, i) => { s.values = m.ys[i]; if (s.points) s.colors = m.cs[i]; s.spanGaps = !s.points; });
      return { x: m.x, xLabel: 'Outdoor', xAxis: 'Outdoor air at the unit (°C)', xFmt: (v) => fx(v, 1) + ' °C', series, units: ['Hz'], scales: { Hz: { range: (u, a, b) => [0, Math.max(60, b + 5)] } } };
    } };
  const COP_SCATTER = { title: 'COP per outdoor temperature', h: 240, empty: 'No long-term statistics yet.',
    note: 'Points: measured hourly COP (the corrected House heat power ÷ electricity, hours of space heating only, last 30 days) against the air at the outdoor unit (corrected), coloured by compressor frequency (dark: low, yellow: high). Blue: what the plan expects (its steps that heat, at the forecast air at the unit). Low COP at the same temperature usually means a high frequency, a high flow temperature or defrosts.',
    data: async (p) => {
      const rows = await hourly(p, ['E:outdoor_air', 'E:house_heat_power', 'S:elec_power', 'S:compressor_freq', 'E:hot_water_heat_power'], 30);
      const meas = rows.map(([, c]) => { if (!c[0] || c[0].mean == null) return null; const q = kwOf(c[1]), e = kwOf(c[2]); if (!(q > 0.3 && e > 0.1) || (c[4] && c[4].mean > 0.05)) return null; const cop = q / e; return cop > 0.8 && cop < 10 ? [c[0].mean, cop, ramp(c[3] ? c[3].mean : null, ...hzRange(p))] : null; }).filter(Boolean);
      const plan = (p.attr('plan_heat').plan || []).filter((r) => r.cop != null && r.q_set > 0 && r.t_out != null).map((r) => [r.t_out + (p.airOn() ? airShift(r.irr, r.wind) : 0), r.cop]);   // on the same air as the points
      if (!meas.length && !plan.length) return null;
      const m = xyMerge([meas, plan]);
      return { x: m.x, xLabel: 'Outdoor', xAxis: outAxis(p), xFmt: (v) => fx(v, 1) + ' °C', units: ['COP'], scales: { COP: { range: (u, a, b) => [0, Math.max(6, b + 0.5)] } },
        series: [{ label: 'Measured (hourly)', unit: 'COP', color: p.theme.meas, points: true, size: 2.5, values: m.ys[0], colors: m.cs[0] }, { label: 'Plan (expected)', unit: 'COP', color: PAL.plan, points: true, size: 2, values: m.ys[1], opacity: 0.6 }] };
    } };
  const MODEL_CHECK = { title: 'Model check: measured vs simulated room temperature', h: 220, empty: 'No fit yet.',
    note: 'The House model run freely over the last week, restarted from the measurement every 24 h. Grey: measured, blue: the model; the band is ± the model error (24 h). Drag to zoom.',
    data: (p) => {
      const v = p.attr('fit_status').validation || []; if (!v.length) return null;
      const e = p.sv(p.E('fit_rmse')) || 0, x = v.map((r) => isoS(r.start));
      return { time: true, x, xLabel: 'Time', series: [{ label: 'Measured + error', unit: '°C', color: p.theme.measLight, width: 0, values: v.map((r) => r.measured == null ? null : r.measured + e) },
        { label: 'Measured − error', unit: '°C', color: p.theme.measLight, width: 0, values: v.map((r) => r.measured == null ? null : r.measured - e) },
        { label: 'Measured', unit: '°C', color: p.theme.meas, values: v.map((r) => r.measured) }, { label: 'Model', unit: '°C', color: PAL.plan, values: v.map((r) => r.model) }],
        bands: [[0, 1, '#888888', 0.15]], units: ['°C'] };
    } };
  const MODEL_ERROR = { title: 'Model error and live correction over time (K)', h: 220, empty: 'No long-term statistics yet.',
    note: 'Hourly means over the last 30 days. Model error: the House model\'s 24 h simulation error after each fit. Model bias: the heat (kW) the plan adds to the House model now (0: the model is right).',
    data: async (p) => {
      const rows = await hourly(p, ['E:fit_rmse', 'E:model_bias'], 30); if (!rows.length) return null;
      return { time: true, x: rows.map((r) => r[0]), xLabel: 'Time', units: ['K'], series: [{ label: 'Model error (24 h)', unit: 'K', color: PAL.cap, values: rows.map((r) => r[1][0] ? r[1][0].mean : null), spanGaps: true },
        { label: 'Model bias', unit: 'kW', color: PAL.plan, values: rows.map((r) => r[1][1] ? r[1][1].mean : null), spanGaps: true }] };
    } };
  // the measured saving over the last n days: the sum over the compared days, and how many were not compared
  // (in electricity too: kWh saved, first with a fixed tariff, where the € only follow from it)
  function measuredSaving(p, n) {
    const ds = ((p.ws.saving || {}).days || []), cut = tf(nowS() - n * D, 'ymd'), sel = ds.filter((d) => d.date >= cut);
    const ok = sel.filter((d) => d.status !== 'missing'), miss = sel.length - ok.length;
    if (!ok.length) return p.ws.saving ? (p.ws.saving.message || T('no days yet')) : '–';
    const eur = money(ok.reduce((s, d) => s + (d.saving || 0), 0), ' '), ks = ok.map(savingKwh).filter((v) => v != null);
    const kwh = ks.length ? fx(ks.reduce((s, v) => s + v, 0), 1) + ' kWh' : null;
    const main = p.tariffKind() === 'fixed' && kwh ? kwh + ' (' + eur + ')' : eur + (kwh ? ' · ' + kwh : '');
    return main + ' (' + ok.length + ' d' + (miss ? ', ' + miss + T(' not compared') : '') + ')';
  }
  // a day's saving in kWh of electricity (history/saving.py saving_kwh; days stored before it: from the € and kWh fields)
  function savingKwh(d) {
    if (d.saving_kwh != null) return d.saving_kwh;
    if (d.status === 'no_heating') return 0;
    if (d.baseline_kwh == null || d.measured_kwh == null) return null;
    const per = d.baseline_cost > 0 && d.baseline_kwh > 0 ? d.baseline_kwh / d.baseline_cost : 0;
    return d.baseline_kwh - d.measured_kwh + (d.stored_heat_credit || 0) * per;
  }
  async function energyBars(p, which) {
    const per = LS.get('costPer', 'day'), days = per === 'day' ? 14 : per === 'week' ? 84 : 365;
    const rows = await hourly(p, ['E:house_heat_power', 'E:hot_water_heat_power', 'S:elec_power', 'S:price', 'E:plan_cost', 'E:plan_saving'], days);
    if (!rows.length) return null;
    const allIn = p.priceAllIn(), pu = ((p.st(p.S('price')) || {}).attributes || {}).unit_of_measurement;
    const key = (t) => { const d = tf(t, 'ymd'); if (per === 'day') return d; if (per === 'month') return d.slice(0, 7) + '-01';
      const dt = new Date(d + 'T12:00:00Z'), wd = (dt.getUTCDay() + 6) % 7; dt.setUTCDate(dt.getUTCDate() - wd); return dt.toISOString().slice(0, 10); };
    const agg = new Map();
    for (const [t, c] of rows) {
      const k = key(t); if (!agg.has(k)) agg.set(k, { house: 0, hw: 0, el: 0, elp: 0, cost: 0, pc: [], ps: [] }); const a = agg.get(k);
      const tp = p.tariffPrice(t + H / 2);           // fixed / two-rate: the tariff's price, not the sensor's
      const q = kwOf(c[0]), w = kwOf(c[1]), e = kwOf(c[2]), pr = tp != null ? tp : c[3] && c[3].mean != null ? allIn(c[3].mean * convFactor(pu, '€/kWh')) : null;
      if (q != null) a.house += Math.max(0, q); if (w != null) a.hw += Math.max(0, w); if (e != null) { a.el += e; if (pr != null) { a.cost += e * pr; a.elp += e; } }
      if (c[4] && c[4].mean != null) a.pc.push(c[4].mean); if (c[5] && c[5].mean != null) a.ps.push(c[5].mean);
    }
    if (which === 'cost') {                          // the measured saving per day (history/saving.py): ok, no heating or missing
      const first = [...agg.keys()].sort()[0] || '9999';
      for (const d of ((p.ws.saving || {}).days || [])) {
        const k = key(isoS(d.date + 'T12:00:00Z')); if (k < first) continue;
        if (!agg.has(k)) agg.set(k, { house: 0, hw: 0, el: 0, elp: 0, cost: 0, pc: [], ps: [] });
        const a = agg.get(k); a.sv = a.sv || 0; a.svk = a.svk || 0; a.nOk = a.nOk || 0; a.miss = a.miss || [];
        if (d.status === 'missing') a.miss.push(d.date.slice(5) + ': ' + msgT(d.reason)); else { a.sv += d.saving || 0; a.svk += savingKwh(d) || 0; a.nOk++; }
      }
    }
    const ks = [...agg.keys()].sort(), x = ks.map((k) => isoS(k + 'T00:00:00Z') - tzOffset(isoS(k + 'T00:00:00Z'))), A = ks.map((k) => agg.get(k));
    const mean = (l) => l.length ? l.reduce((s, v) => s + v, 0) / l.length : null, nd = (k) => per === 'day' ? 1 : per === 'week' ? 7 : 30.4;
    const xFmt = (v) => per === 'month' ? tf(v + 2 * D, 'mon') : (per === 'week' ? T('week of ') : '') + tf(v, 'day');
    const sz = per === 'day' ? 0.7 : 0.75;
    if (which === 'energy') {
      return { time: true, x, xLabel: per, xFmt, units: ['kWh', 'COP'], scales: { kWh: { range: (u, a, b) => [0, b * 1.08] }, COP: { range: (u, a, b) => [0, Math.max(6, b)] } },
        series: [...(HW(p) ? [{ label: 'Heat delivered to hot water', unit: 'kWh', color: PAL.hw, bars: sz, area: 0.8, width: 0, values: A.map((a) => a.house + a.hw), fmt: (v) => fx(v, 1) + T(' kWh (with house)') }] : []),
          { label: 'Heat delivered to house', unit: 'kWh', color: p.theme.meas, bars: sz, area: 0.85, width: 0, values: A.map((a) => a.house), fmt: (v) => fx(v, 1) + ' kWh' },
          { label: 'Electricity', unit: 'kWh', color: p.theme.measDark, bars: sz * 0.45, area: 1, width: 0, values: A.map((a) => a.el), fmt: (v) => fx(v, 1) + ' kWh' },
          { label: 'COP', unit: 'COP', color: PAL.plan, width: 2, values: A.map((a) => a.el > 0.1 ? (a.house + a.hw) / a.el : null), spanGaps: true }] };
    }
    const hasSv = A.some((a) => a.nOk || (a.miss && a.miss.length));
    return { time: true, x, xLabel: per, xFmt, units: hasSv ? ['€', '€ total'] : ['€'], scales: { '€': { range: (u, a, b) => [Math.min(0, a), b * 1.1 || 1] }, '€ total': { range: (u, a, b) => [Math.min(0, a), Math.max(0, b) * 1.1 || 1] } },
      series: [{ label: 'Electricity cost', unit: '€', color: p.theme.meas, bars: sz, area: 0.85, width: 0, values: A.map((a) => a.el > 0 && a.elp >= 0.9 * a.el ? a.cost : null), fmt: (v) => money(v, ' ') },   // the price not known for a tenth or more: no bar
        { label: 'Plan cost (expected)', unit: '€', color: PAL.plan, width: 2, values: A.map((a) => { const m = mean(a.pc); return m == null ? null : m * nd(); }), fmt: (v) => money(v, ' '), spanGaps: true },
        { label: 'Measured saving vs plain thermostat', unit: '€', color: PAL.wanted, bars: sz * 0.45, area: 0.9, width: 0, values: A.map((a) => a.nOk ? a.sv : null),
          fmt: (v, i) => money(v, ' ') + (A[i] && A[i].svk != null ? ', ' + fx(A[i].svk, 1) + ' kWh' : '') + (A[i] && A[i].miss && A[i].miss.length ? T(' (@1 days compared, @2 not)').split('@1').join(String(A[i].nOk)).split('@2').join(String(A[i].miss.length)) : '') },
        { label: 'Not compared (data missing)', unit: '€', color: PAL.cap, points: true, size: 3.5, values: A.map((a) => a.miss && a.miss.length ? 0 : null),
          fmt: (v, i) => (A[i].miss || []).join('; ') || '–' },
        { label: 'Measured saving, cumulative', unit: '€ total', color: PAL.wanted, width: 2, spanGaps: true, values: (() => { let c = 0, any = false; return A.map((a) => { if (a.nOk) { c += a.sv; any = true; } return any ? c : null; }); })(), fmt: (v) => money(v, ' ') }] };
  }

  // ------------------------------------------------------------------ the Energy flows card (Now & plan, at the top)
  // A flat schematic of the heat pump, the water loop and the house with the energy flows as arrows, their widths on
  // one kW scale for every hour shown: the heat pump's air + electricity = heat (measured, corrected), the water loop
  // (corrected flow, return and pump flow; the heat meter's with one), and the house's balance from the fitted House
  // model (ha/energy_flow.py: sun, emitters, people and appliances, losses by the temperature difference and by wind,
  // the heat stored in or drawn from the house). Now: the live values; the hours of the last day and of the plan from
  // panel_data's energy_flow. Colours: the panel's own (Okabe-Ito, PAL; electricity the graphs' electricity grey).
  const SVGNS = 'http://www.w3.org/2000/svg';
  function sv(tag, attrs, ...kids) {
    const e = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'text') e.textContent = T(v); else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v === true ? '' : k === 'aria-label' ? T(v) : v);
    }
    for (const c of kids.flat()) if (c != null && c !== false) e.append(c);
    return e;
  }
  // the quantities' colours: the same as in the graphs where they have one (hot water pink, the second heat source
  // vermillion, other heat sources brown, the room target green, electricity the graphs' electricity grey); the rest
  // from the same Okabe-Ito set: the cold side / outdoor air sky blue, the warm side / heat orange, sun yellow,
  // the loss through the walls blue; the heat stored in the house the graphs' measured grey
  const efCol = (th) => ({ air: PAL.plan2, heat: PAL.low, elec: th.measDark, sun: PAL.yellow, trans: PAL.plan, wind: PAL.plan2,
    internal: PAL.other[0], other: PAL.other[0], hybrid: PAL.cap, dhw: PAL.hw, store: th.measDark, comfort: PAL.comfort, hard: PAL.hard });   // store: validated against the house's other arrows (dataviz validator, both modes)
  // the Energy flows diagram: a whole number without its decimals (HeishaMon's whole-degree and whole-Hz readings read
  // 41 °C, not 41.0 °C), other values as fx / fmtU
  const fxD = (v, d = 1) => { const s = fx(v, d); return /^-?\d+\.0+$/.test(s) ? s.replace(/\.0+$/, '').replace(/^-0$/, '0') : s; };
  const fmtUD = (v, u) => v == null ? '–' : fxD(v, UNIT_DEC[u] ?? 2) + (u === 'COP' ? '' : ' ' + CU(u));
  const EF_KW = (v) => v == null || !Number.isFinite(+v) ? '–' : fxD(v, Math.abs(v) < 9.95 ? 1 : 0) + ' kW';
  // two decimals for the heat pump's own heat, electricity and air: one looked like Panasonic's estimate in 200 W steps
  const EF_KW2 = (v) => v == null || !Number.isFinite(+v) ? '–' : fx(v, Math.abs(v) < 9.995 ? 2 : 1) + ' kW';
  const EF_SIGNED = (v) => v == null || !Number.isFinite(+v) ? '–' : (v > 0.05 ? '+' : v < -0.05 ? '−' : '') + fxD(Math.abs(v), 1) + ' kW';
  // the house as a heat store outside its scale (models/energy_balance.py store_levels: the content is not clamped)
  // the stored heat against the house at the target (0), with its sign
  const vsTarget = (v, d) => { const x = fxD(Math.abs(v), d); return (/[1-9]/.test(x) ? (v > 0 ? '+' : '−') : '') + x + ' kWh'; };
  const storeOut = (st) => st.kwh > st.cap ? T('The walls and floors are warmer than the upper limit: the house gives that heat off first. ')
    : st.kwh < 0 ? T('Below the lower limit: the house needs heat. ') : '';
  // the sun's elevation and azimuth (° from north, east 90) at unix time t for a place (the usual low-precision formula, ~1°)
  const sunPos = (t, lat, lon) => {
    const R = Math.PI / 180, d = t / 86400 - 10957.5, g = (357.529 + 0.98560028 * d) * R, q = 280.459 + 0.98564736 * d;
    const L = (q + 1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) * R, e = (23.439 - 0.00000036 * d) * R;
    const ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L)), dec = Math.asin(Math.sin(e) * Math.sin(L));
    const ha = (((18.697374558 + 24.06570982441908 * d) % 24) * 15 + lon) * R - ra, la = lat * R;
    const el = Math.asin(Math.sin(la) * Math.sin(dec) + Math.cos(la) * Math.cos(dec) * Math.cos(ha));
    const az = Math.atan2(-Math.sin(ha), Math.tan(dec) * Math.cos(la) - Math.sin(la) * Math.cos(ha));
    return { el: el / R, az: ((az / R) % 360 + 360) % 360 };
  };
  const EF_W = 26, EF_MIN = 3;                     // px of the widest arrow; the thinnest drawn
  // what each flow is and where it comes from (the tooltips)
  const EF_INFO = {
    air: ['Energy from the outdoor air', 'The heat the outdoor coil (evaporator) takes from the outdoor air: heat − electricity.'],
    elec: ['Electricity', 'The heat pump\'s electricity (compressor, fan, pump and controls).'],
    heat: ['Heat into the water', 'The heat the condenser gives the heating water: air + electricity (house and hot water together).'],
    cop: ['COP', 'Heat ÷ electricity: how many kW of heat per kW of electricity.'],
    hz: ['Compressor', 'The compressor frequency.'],
    emit: ['Emitters', 'The heat the radiators, underfloor heating or fancoils give the house.'],
    sun: ['Sun', 'Sun through the windows: the House model\'s solar gain on the irradiance (Open-Meteo), part at once and part via the 3 h smoothed irradiance.'],
    internal: ['People and appliances', 'The internal heat gains the House model learned (people, cooking, appliances), with their daily profile. Below 0: the house loses more than the model\'s losses (e.g. ventilation).'],
    other: ['Other heat sources', 'The observed other heat sources (a stove, an airco, an electric heater).'],
    hybrid: ['{src}', 'The second heat source\'s heat into the house.'],
    osrc: ['Other heat source', 'Observed, not steered: the plan counts the heat it gives now and lets it fade out.'],
    quiet: ['Quiet mode', 'The heat pump\'s quiet mode (HeishaMon): the fan and compressor run slower, so it is quieter but gives less heat at the top.'],
    powerful: ['Powerful mode', 'Powerful mode (HeishaMon): the heat pump runs at a higher output for 30, 60 or 90 minutes.'],
    steril: ['Sterilisation', 'The tank is heated to its sterilisation temperature against legionella (HeishaMon), usually with the backup heater.'],
    tankheat: ['Tank heater', 'An electric heater heats the tank: the external heater (HeishaMon), or the backup heater while the three-way valve is on the tank.'],
    trans: ['Loss through the walls', 'Transmission: heat loss × (room − outdoor). The House model\'s fitted heat loss (kW/K).'],
    wind: ['Loss by wind', 'The extra loss in wind: the fitted wind term × wind speed × (room − outdoor).'],
    store: ['Stored in the house', 'Heat in − heat out: stored in the room air, furnishings, walls and floors (+), or drawn from them (−).'],
    room: ['Room', 'The room temperature and its target.'],
    dhw: ['Hot water', 'The heat pump heats the hot-water tank instead of the house (the three-way valve on the tank).'],
    flow: ['Flow temperature', 'The water to the house.'], ret: ['Return temperature', 'The water back from the house.'],
    lpm: ['Pump flow', 'The water flow through the heat pump.'], out: ['Outdoor air', ''], wind_s: ['Wind', 'Wind speed (Open-Meteo).'],
    irr: ['Sun', 'Solar irradiance on a horizontal surface (Open-Meteo).'], fan: ['Fan', 'The outdoor fan\'s speed (raw HeishaMon).'],
    dis: ['Hot gas', 'The refrigerant leaving the compressor towards the condenser (raw HeishaMon).'], hp: ['High pressure', 'The refrigerant pressure on the hot side (raw HeishaMon).'], eva: ['Evaporator outlet', 'The refrigerant leaving the outdoor coil (raw HeishaMon).'],
    rh: ['Humidity', 'The outdoor relative humidity (Open-Meteo). Moist air near 0 °C frosts the outdoor coil faster: more defrosts.'],
    sky: ['Weather', 'Open-Meteo\'s weather of the hour: clouds, rain or snow, fog and the snow lying on the roof and the ground, drawn over the house. Drawn only: the plan uses the temperature, wind, sun and humidity.'],
    frost: ['Frost on the outdoor unit', 'Air near 0 °C and wet (rain, snow, fog or humid air): ice builds up on the outdoor coil, so defrosts come. The plan counts them in the heat pump\'s output.'],
    plim: ['Power limit', 'The most electricity the heat pump may use (Power limit now, Power limit for the plan and the power limit schedules).'],
    defrost: ['Defrost', 'The outdoor coil is being defrosted.'],
    hex: ['Heat exchanger outlet', 'The heating water leaving the plate heat exchanger (the condenser), before the backup heater.'],
    xv: ['Expansion valve', 'The refrigerant expands here, gets cold and goes to the outdoor coil.'],
    liq: ['Liquid line', 'The refrigerant leaving the condenser towards the expansion valve (raw HeishaMon): a few degrees above the return water when the condenser works well.'],
    bh: ['Backup heater', 'The electric heater in the water after the heat exchanger: electricity straight into the water, at a COP of 1.'],
    pipe: ['Outdoor pipe', 'The refrigerant pipe of the outdoor coil (raw HeishaMon). Below 0 °C frost can build on the coil; the heat pump starts a defrost by this temperature and ends it when the pipe is warm again.'],
  };

  class EnergyFlow {
    constructor(p) {
      this.p = p; this.selTs = null; this.key = null; this.ups = [];
      this.$time = h('div', { class: 'ef-time' }); this.$svg = h('div', { class: 'ef-svg' });
      this.$legend = h('div', { class: 'derived ef-legend' });
      this.el = h('div', { class: 'ef' }, this.$time, this.$svg, this.$legend);
      // redraw on width changes only: the redraw itself changes the height, which on iOS fired it again and again
      if (typeof ResizeObserver !== 'undefined') { this._roW = null; this._ro = new ResizeObserver((es) => { const w = Math.round(es[0].contentRect.width);
        if (w === this._roW) return; this._roW = w; this.update(); }); this._ro.observe(this.el); }
    }
    data() { return this.p.ws.energy_flow || null; }
    frames() { const d = this.data(); return (d && Array.isArray(d.frames) ? d.frames : []).filter((f) => isoS(f.ts) != null); }
    // now: the live values (measured, corrected), the house's balance from panel_data (the House model on them)
    live() {
      const p = this.p, d = this.data() || {}, nw = d.now || {}, el = p.elecKw();
      const heat = p.sv(p.E('heat_power')), on = heat != null && el != null && heat > 0.05 && el > 0.02, corr = p.waterCorr() != null;
      const valve = p.st(p.S('three_way_valve')), dfr = p.st(p.S('defrost')), plw = p.attr('water_target').power_limit || {};
      const lpE = p.st(p.E('corrected_flow_rate')) ? p.E('corrected_flow_rate') : p.S('pump_flow');
      const air = p.airOn() ? p.sv(p.E('outdoor_air')) : null;
      const onS = (k) => /^(on|1|true|active)$/i.test((p.st(p.S(k)) || {}).state || '');
      // a level from a number or a select's option ("Level 2", "Off"): 0 off
      const lvl = (k) => { const s = p.st(p.S(k)); if (!s || /^(unknown|unavailable|off|none|false)$/i.test(s.state)) return 0; const m = String(s.state).match(/\d+/); return m ? +m[0] : 1; };
      // the second heat source on: its real activity when that sensor is set, else the plan's on/off now
      const bA = p.st(p.S('boiler_active')), bS = p.st(p.E('second_heat_source'));
      const boilerOn = bA && !/^(unknown|unavailable)$/i.test(bA.state) ? (num(bA.state) != null ? num(bA.state) > 0 : /^(on|true|active|heat)/i.test(bA.state)) : bS ? bS.state === 'on' : null;
      // the refrigerant goes the other way only while heat comes out of the water: the defrost flag is on before and after it too
      const dfrOn = !!(dfr && /^(on|1|true|defrost.*)$/i.test(dfr.state)), rev = dfrOn && (heat == null || heat < -0.05);
      return { kind: 'now', ts: new Date().toISOString(), heat_kw: heat, elec_kw: el, air_kw: on || (rev && heat != null && el != null) ? heat - el : null, rev, cop: on ? heat / el : null,
        hz: p.sv(p.S('compressor_freq')), flow: p.sv(corr ? p.E('corrected_flow_temperature') : p.S('outlet')), ret: p.sv(corr ? p.E('corrected_return_temperature') : p.S('inlet')),
        lpm: p.sv(lpE), t_air: air, t_out: num(nw.t_out), wind: num(nw.wind), irr: num(nw.irr), rh: num(nw.rh), sky: nw.sky || null,
        p_limit: (num(plw.limit_w) || 0) > 0 ? plw.limit_w / 1000 : null, p_capped: !!plw.capped, room: p.sv(p.S('room')),
        target: num(nw.target) != null ? num(nw.target) : num(p.setting('target_temp', 'number')), tmin: num(nw.tmin), tmax: num(nw.tmax),
        house: nw.house || null, store: nw.store || null, house_kw: p.sv(p.E('house_heat_power')), dhw_kw: p.sv(p.E('hot_water_heat_power')), radiators_kw: num(nw.radiators_kw), emit_from: nw.emit_from,
        tank: !!(valve && /^(tank|dhw|hot.?water|on|1|true)$/i.test(valve.state)), tank_temp: p.sv(p.S('tank_temp')), tank_target: p.sv(p.S('tank_target')),
        tank_mode: ((s) => s && !/^(unknown|unavailable)$/i.test(s.state) ? String(s.state) : null)(p.st(p.S('tank_run_mode'))), defrost: dfrOn,
        fan: p.sv(p.S('fan_speed')), dis: p.sv(p.S('discharge_temp')), eva: p.sv(p.S('eva_outlet')), xv: p.sv(p.S('expansion_valve')), pipe: p.sv(p.S('outdoor_pipe')), liq: p.sv(p.S('inside_pipe')), hp: p.sv(p.S('high_pressure')), hex: p.sv(p.S('hex_outlet')),
        ...((hn) => hn && hn.how ? { bh_kw: num(hn.kw), bh_how: hn.how } : hn ? { bh_kw: null, bh_how: null } :   // heatpump/backup_heater.py
          { bh_kw: /^(on|1|true)$/i.test((p.st(p.S('heater_on')) || {}).state || '') ? (num((p.attr('water_target').backup_heater || {}).kw) || num(p.setting('heater_kw', 'number')) || 3) : null, bh_how: 'setting' })(p.attr('water_target').heater_now), cop15: p.sv(p.E('cop_now')),
        heater: onS('heater_on'), ext_heat: onS('ext_heater_on'), steril: onS('sterilization'), quiet: lvl('quiet_mode'), powerful: lvl('powerful_mode'),
        boiler_on: boilerOn, boiler_real: !!(bA && !/^(unknown|unavailable)$/i.test(bA.state)), others: p.attr('other_heat').sources || [] };
    }
    frame() {
      if (this.selTs == null) return this.live();
      const f = this.frames().find((x) => x.ts === this.selTs);
      if (!f) { this.selTs = null; return this.live(); }
      return f;
    }
    // one kW scale for every hour shown and now: the largest flow is EF_W px wide
    scale(cur) {
      let mx = 1;
      const look = (f) => { if (!f) return; for (const k of ['heat_kw', 'air_kw', 'elec_kw', 'boiler_kw']) { const v = num(f[k]); if (v != null) mx = Math.max(mx, Math.abs(v)); }
        const hb = f.house; if (hb) for (const k of ['emit_kw', 'sun_kw', 'internal_kw', 'other_kw', 'trans_kw', 'wind_kw', 'stored_kw', 'boiler_kw']) { const v = num(hb[k]); if (v != null) mx = Math.max(mx, Math.abs(v)); } };
      for (const f of this.frames()) look(f); look(cur);
      return EF_W / mx;
    }
    narrow() { const w = this.el.clientWidth || this.p.clientWidth || 1000; return w < 640; }
    select(ts) { this.selTs = ts; this.update(); }
    step(dir) {
      const fr = this.frames(), n = nowS(); if (!fr.length) return;
      const idx = this.selTs == null ? fr.findIndex((f) => isoS(f.ts) + 3600 > n) : fr.findIndex((f) => f.ts === this.selTs);
      const cur = idx < 0 ? (dir < 0 ? fr.length : -1) : idx, j = clamp(cur + dir, 0, fr.length - 1);
      this.select(fr[j].ts);
    }
    update() {
      if (this.p._tipAt && this.el.contains(this.p._tipAt) && this.p._tipPinned) return;   // an open (pinned) tooltip: keep it
      const f = this.frame(), d = this.data() || {}, nar = this.narrow();
      const fitted = !!d.fitted, hyb = !!d.hybrid && this.p.setting('hybrid', 'switch') === true;
      const p = this.p, extras = ['fan_speed', 'discharge_temp', 'eva_outlet', 'outdoor_pipe', 'inside_pipe', 'high_pressure', 'heater_on', 'hex_outlet', 'ext_heater_on', 'sterilization', 'quiet_mode', 'powerful_mode'].filter((k) => p.st(p.S(k))).join(',');
      const osig = (p.attr('other_heat').sources || []).map((x) => x.id + ':' + x.kind + ':' + (x.own_room ? 1 : 0)).join(';');
      // the hot-water tank only when HeishaMon's DHW installed (TOP100) says Installed (HW)
      const dhw = HW(p);
      const key = [nar, fitted, hyb, dhw, extras, osig, p.srcKind(), p.themeKey, SRC.name].join('|');
      if (key !== this.key) { this.key = key; this.build(nar, fitted, hyb, dhw); }
      this.px = this.scale(f);
      this.cur = f;
      for (const u of this.ups) { try { u(f); } catch (e) { console.error('HeishaOpt energy flow', e); } }
      this.renderTime(f);
      this.$legend.textContent = this.data() && !fitted ? T('The house\'s flows (sun, losses, storage) appear after the first fit of the House model; until then the heat pump side only.')
        : T('Arrow widths on one kW scale for every hour shown. Dashed outline: an estimate from the fitted House model; solid: measured (corrected)') + (f.kind === 'plan' ? T(', here planned.') : '.');
    }
    // the time control: Now, a step back and forward, and the hours as a strip (measured grey, plan blue, as in the graphs)
    renderTime(f) {
      const fr = this.frames(), n = nowS(), th = this.p.theme;
      const t = isoS(f.ts), lab = f.kind === 'now' ? T('Now · live') : f.kind === 'plan' ? tf(t, 'dhm') + T(' · planned (') + (f.hours && f.hours < 0.99 ? Math.round(f.hours * 60) + ' min' : T('hourly mean')) + ')' : tf(t, 'dhm') + T(' · measured (hourly mean)');
      const mx = Math.max(1, ...fr.map((x) => num(x.heat_kw) || 0));
      const strip = h('div', { class: 'ef-strip', role: 'slider', tabindex: '0', 'aria-label': 'Hour shown', 'aria-valuemin': '0', 'aria-valuemax': String(Math.max(0, fr.length - 1)),
        'aria-valuenow': String(Math.max(0, fr.findIndex((x) => x.ts === this.selTs))), 'aria-valuetext': lab,
        onkeydown: (e) => { if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); this.step(e.key === 'ArrowLeft' ? -1 : 1); this.$time.querySelector('.ef-strip').focus(); } else if (e.key === 'Home' || e.key === 'Escape') this.select(null); } });
      let nowDone = false;
      for (const x of fr) {
        const tx = isoS(x.ts);
        if (!nowDone && tx > n - 1800 && x.kind === 'plan') { strip.append(h('span', { class: 'ef-now' + (this.selTs == null ? ' on' : ''), title: T('Now'), onclick: () => this.select(null) })); nowDone = true; }
        const v = num(x.heat_kw) || 0, col = x.kind === 'plan' ? PAL.plan : th.meas;
        strip.append(h('span', { class: 'ef-h' + (x.ts === this.selTs ? ' on' : ''), title: tf(tx, 'dhm') + ' · ' + (x.kind === 'plan' ? 'plan' : 'measured') + T(' · heat ') + EF_KW(v),
          onclick: () => this.select(x.ts) }, h('i', { style: 'height:' + Math.max(2, Math.round(22 * v / mx)) + 'px;background:' + col })));
      }
      if (!nowDone) strip.append(h('span', { class: 'ef-now' + (this.selTs == null ? ' on' : ''), title: T('Now'), onclick: () => this.select(null) }));
      const focus = this.p.shadowRoot && this.p.shadowRoot.activeElement && this.$time.contains(this.p.shadowRoot.activeElement);
      this.el.classList.toggle('ef-anim', EF_ANIM.get()); this.el.classList.toggle('ef-nowx', !EF_WX.get());
      swap(this.$time, h('div', { class: 'ef-ctl' },
        h('button', { class: 'chipbtn' + (this.selTs == null ? ' on' : ''), onclick: () => this.select(null) }, 'Now'),
        h('button', { class: 'chipbtn', title: 'An hour back', 'aria-label': 'An hour back', onclick: () => this.step(-1), disabled: !fr.length }, '◀'),
        h('button', { class: 'chipbtn', title: 'An hour on', 'aria-label': 'An hour on', onclick: () => this.step(1), disabled: !fr.length }, '▶'),
        h('span', { class: 'ef-when' + (f.kind === 'plan' ? ' plan' : '') }, lab),
        h('button', { class: 'chipbtn ef-wxbtn' + (EF_WX.get() ? ' on' : ''), 'aria-pressed': String(EF_WX.get()), title: T('Clouds, rain, snow, fog and frost of the hour over the house (Open-Meteo)'),
          onclick: () => { EF_WX.set(!EF_WX.get()); this.key = null; this.update(); } }, 'Weather'),
        h('button', { class: 'chipbtn ef-animbtn' + (EF_ANIM.get() ? ' on' : ''), 'aria-pressed': String(EF_ANIM.get()), title: T('Moving dots along the flows, the fan and pump turning, flames and heaters glowing (starts from your system\'s animation setting)'),
          onclick: () => { EF_ANIM.set(!EF_ANIM.get()); this.key = null; this.update(); } }, 'Animate')), fr.length ? strip : null,
        fr.length ? h('div', { class: 'ef-axis' }, h('span', {}, 'last 24 h, measured'), h('span', {}, 'the plan')) : null);
      if (focus) { const s = this.$time.querySelector('.ef-strip'); if (s) s.focus(); }
    }

    // ---- the drawing (built once per layout; the updaters set the values)
    build(nar, fitted, hyb, dhwShown) {
      const p = this.p, th = p.theme, C = efCol(th), ups = this.ups = [];
      const G = nar ? { hx: 20, hy: 64, ux: 20, uy: 64 + 480, W: 490, H: 64 + 480 + 350 } : { hx: 10, hy: 64, ux: 620, uy: 64, W: 1174, H: 64 + 380 };
      const svg = sv('svg', { viewBox: '0 0 ' + G.W + ' ' + G.H, class: 'ef-draw', role: 'img', 'aria-label': 'Energy flows: heat pump, water loop and house' });
      const lay = { bands: sv('g', {}), pipes: sv('g', {}), parts: sv('g', {}), labels: sv('g', {}) };
      svg.append(lay.pipes, lay.bands, lay.parts, lay.labels);
      // the entity behind a value (now and the measured hours; a plan hour has none): a click opens it
      const eidOf = (k, f) => {
        if (!f || f.kind === 'plan') return null;
        const corr = p.waterCorr() != null, has = (e) => p.st(e) ? e : null, live = f.kind === 'now';
        const m = { out: live && p.airOn() ? p.E('outdoor_air') : p.S('outdoor_hp'), hz: p.S('compressor_freq'), cop: p.E('cop_now'),
          dhw: p.S('three_way_valve'), defrost: p.S('defrost'), fan: p.S('fan_speed'), dis: p.S('discharge_temp'), eva: p.S('eva_outlet'), xv: p.S('expansion_valve'), pipe: p.S('outdoor_pipe'),
          air: p.E('heat_power'), heat: p.E('heat_power'), elec: p.S('elec_power'), room: p.S('room'),
          lpm: has(p.E('corrected_flow_rate')) || p.S('pump_flow'), flow: corr ? p.E('corrected_flow_temperature') : p.S('outlet'),
          ret: corr ? p.E('corrected_return_temperature') : p.S('inlet'), emit: has(p.E('radiator_heat')) || p.E('house_heat_power'),
          other: p.E('other_heat'), hybrid: p.E('second_heat_source'), plim: p.Ed('power_limit', 'number'), liq: p.S('inside_pipe'), hex: p.S('hex_outlet'), hp: p.S('high_pressure'), bh: p.S('heater_on'),
          quiet: p.S('quiet_mode'), powerful: p.S('powerful_mode'), steril: p.S('sterilization'), tankheat: p.st(p.S('ext_heater_on')) ? p.S('ext_heater_on') : p.S('heater_on') }[k];
        return m && p.st(m) ? m : null;
      };
      const hoverDev = !!(window.matchMedia && window.matchMedia('(hover: hover) and (pointer: fine)').matches);
      const tipOn = (el, k, fn) => {         // hover / tap / focus: the panel's tooltip box with the value and its source
        el.setAttribute('tabindex', '0'); el.setAttribute('role', 'button'); el.setAttribute('aria-label', L(EF_INFO[k] ? EF_INFO[k][0] : k)); el.classList.add('ef-hit');
        el._tip = () => { const f = this.cur || {}, [name, what] = EF_INFO[k] || [k, '']; const r = fn ? fn(f) : {};
          const eid = eidOf(k, f);
          return '<p><b>' + esc(L(name)) + (r.v != null ? ': ' + esc(r.v) : '') + '</b></p>' + (what ? '<p>' + esc(L(what)) + '</p>' : '') + (r.src ? '<p><i>' + esc(L(r.src)) + '</i></p>' : '')
            + (eid ? '<p><a class="tip-open" role="button" tabindex="0" data-eid="' + esc(eid) + '">' + esc(L(hoverDev ? T('Click to open') : T('Open'))) + ' ' + esc(eid) + ' ›</a></p>' : ''); };
        el.addEventListener('mouseenter', () => { if (!p._tipPinned) p.tipOpen(el, false); });
        el.addEventListener('mouseleave', () => { if (p._tipAt === el && !p._tipPinned) p.tipClose(); });
        el.addEventListener('focus', () => { if (p._tipAt !== el) p.tipOpen(el, false); });
        el.addEventListener('blur', () => { if (p._tipAt === el && !p._tipPinned) p.tipClose(); });
        el.addEventListener('click', (e) => { e.stopPropagation(); const eid = hoverDev && eidOf(k, this.cur); if (eid) { p.tipClose(); p.moreInfo(eid); return; }
          if (p._tipAt === el && p._tipPinned) p.tipClose(); else p.tipOpen(el, true); });
        el.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (p._tipAt === el && p._tipPinned) p.tipClose(); else p.tipOpen(el, true); } });
        return el;
      };
      const src = (f, what) => f.kind === 'plan' ? T('The plan for this hour (') + what.plan + ').' : f.kind === 'measured' ? T('Measured: the hourly mean of ') + what.hist + '.' : T('Measured now: ') + what.now + '.';
      const model = (f) => f.kind === 'plan' ? T('Estimate from the fitted House model on the plan\'s heat, room and weather forecast.') : f.kind === 'measured'
        ? T('Estimate from the fitted House model on the measured heat and room and Open-Meteo\'s weather for that hour.') : T('Estimate from the fitted House model on the heat now (') + ((this.cur || {}).emit_from || 'radiators') + T('), the room and the weather now (forecast).');
      const meter = (this.data() || {}).meter;
      const corrNow = meter ? T('the heat meter') : T('HeishaOpt\'s corrected sensors');
      // a value box: label above, value below (a sub line optional); dashed: a model estimate
      const box = (x, y, label, k, val, opts = {}) => {
        const w = opts.w || 104, hh = opts.sub ? 52 : 42;   // opts.sub: (f) => the line under the value
        const r = sv('rect', { x, y, width: w, height: hh, rx: 6, class: 'ef-box' + (opts.model ? ' model' : '') });
        const tl = sv('text', { x: x + w / 2, y: y + 14, class: 'ef-lab', 'text-anchor': 'middle', text: label });
        const tv = sv('text', { x: x + w / 2, y: y + 32, class: 'ef-val', 'text-anchor': 'middle' });
        const ts = opts.sub ? sv('text', { x: x + w / 2, y: y + 46, class: 'ef-sub', 'text-anchor': 'middle' }) : null;
        const g = tipOn(sv('g', { class: 'ef-b ef-k-' + k }, r, tl, tv, ts), k, opts.tip);
        if (opts.swatch) { const q = sv('rect', { x: x + 6, y: y + 8, width: 8, height: 8, rx: 2, fill: opts.swatch }); g.append(q);
          if (opts.revSwatch) ups.push((f) => q.setAttribute('fill', f.rev ? opts.revSwatch : opts.swatch)); }
        ups.push((f) => { const v = val(f); tv.textContent = v == null ? '–' : v; if (ts) ts.textContent = opts.sub(f) || ''; if (opts.show) g.style.display = opts.show(f) ? '' : 'none'; });
        lay.labels.append(g); return g;
      };
      // an energy arrow along points (the last segment gives the head), width on the kW scale; a pill with its value
      const arrow = (pts0, k, col, getV, opts = {}) => {   // opts.ptsFn(f) / opts.pillAt(f, width): a moving arrow (the sun); opts.head 'rev': a head only when it runs backwards;
        // opts.revCol: its colour below 0; opts.reverse false: below 0 it still points the same way
        const path = sv('path', { class: 'ef-arrow' + (opts.model ? ' model' : ''), fill: 'none', stroke: col, 'stroke-linejoin': 'round', 'stroke-linecap': 'butt' });
        const head = opts.head === false ? null : sv('polygon', { fill: col, class: 'ef-head' });
        const g = sv('g', { class: 'ef-a ef-k-' + k }, path, head), kwS = opts.fine ? EF_KW2 : EF_KW;
        let pill = null, pt = null, pv = null;
        if (opts.pill) {
          const [px, py] = opts.pill;
          pill = sv('rect', { x: px, y: py, height: 22, rx: 11, class: 'ef-pill' + (opts.model ? ' model' : '') });
          pt = sv('text', { x: px + 10, y: py + 15, class: 'ef-pl' });
          pv = sv('tspan', { class: 'ef-pv' }); pt.append(L(opts.name) + ' ', pv);
          if (opts.pillTop) { const pg = sv('g', { class: 'ef-a ef-k-' + k }, pill, pt); lay.labels.append(tipOn(pg, k, (f) => ({ v: kwS(getV(f)), src: opts.src ? opts.src(f) : '' }))); g._pg = pg; }
          else g.append(pill, pt);
        }
        tipOn(g, k, (f) => ({ v: kwS(getV(f)), src: opts.src ? opts.src(f) : '' }));
        ups.push((f) => {
          let v = num(getV(f)); const show = v != null && Math.abs(v) >= 0.05 && (!opts.show || opts.show(f)); const pts = opts.ptsFn ? opts.ptsFn(f) : pts0;
          g.style.display = show ? '' : 'none'; if (g._pg) g._pg.style.display = g.style.display; if (!show) return;
          const w = Math.max(EF_MIN, Math.abs(v) * this.px), P = v < 0 && opts.reverse !== false ? pts.slice().reverse() : pts;
          const [ax, ay] = P[P.length - 2], [bx, by] = P[P.length - 1], L0 = Math.hypot(bx - ax, by - ay) || 1, ux = (bx - ax) / L0, uy = (by - ay) / L0;
          const shown = head && (opts.head !== 'rev' || v < 0), hl = shown ? Math.min(L0 * 0.8, 5 + w * 0.55) : 0, hw = w / 2 + 4;
          if (head) head.style.display = shown ? '' : 'none';
          const end = [bx - ux * hl, by - uy * hl];
          path.setAttribute('d', 'M' + P.slice(0, -1).map((q) => q.join(' ')).join(' L') + ' L' + end.join(' '));
          path.setAttribute('stroke-width', w.toFixed(1)); if (opts.revCol) { const q = v < 0 ? opts.revCol : col; path.setAttribute('stroke', q); if (head) head.setAttribute('fill', q); }
          if (head) head.setAttribute('points', [[bx, by], [end[0] - uy * hw, end[1] + ux * hw], [end[0] + uy * hw, end[1] - ux * hw]].map((q) => q.map((c) => c.toFixed(1)).join(',')).join(' '));
          if (pill) { if (opts.nameFn) pt.firstChild.textContent = opts.nameFn(v) + ' ';
            pv.textContent = ((typeof opts.approx === 'function' ? opts.approx(f) : opts.approx) ? '~' : '') + (opts.signed ? EF_SIGNED(v) : kwS(Math.abs(v))); const tw = (pt.firstChild.textContent.length + pv.textContent.length) * 6.6 + 20; pill.setAttribute('width', tw.toFixed(0));
              if (opts.pillAt) { const [qx, qy] = opts.pillAt(f, tw); pill.setAttribute('x', qx.toFixed(1)); pill.setAttribute('y', qy.toFixed(1)); pt.setAttribute('x', (qx + 10).toFixed(1)); pt.setAttribute('y', (qy + 15).toFixed(1)); } }
        });
        (opts.layer || lay.bands).append(g); return g;
      };
      // a water pipe: a surface halo under it (bridges at a crossing), coloured by its temperature, dashes moving with the flow
      const pipe = (pts, getT, getLpm, getOn) => {   // getOn(f): false while this branch carries no water (grey, still)
        const d = 'M' + pts.map((q) => q.join(' ')).join(' L');
        const halo = sv('path', { d, class: 'ef-halo' }), line = sv('path', { d, class: 'ef-pipe' }), dots = sv('path', { d, class: 'ef-flow' });
        lay.pipes.append(halo, line, dots);
        ups.push((f) => { const on = !getOn || getOn(f), t = getT(f), col = t == null || !on ? th.meas : ramp(t, 18, 34, [PAL.plan2, th.meas, PAL.low]); line.setAttribute('stroke', col); dots.setAttribute('stroke', col);
          const q = on ? num(getLpm(f)) : 0; dots.style.animationDuration = q > 0.5 ? (24 / (q * 4)).toFixed(2) + 's' : '0s'; dots.classList.toggle('still', !(q > 0.5)); });
      };
      const O = (x, y) => [G.hx + x, G.hy + y], U = (x, y) => [G.ux + x, G.uy + y];
      // a heat source's glyph at (x, y): fuel (a stove or boiler, its flame flickers), electric (an element that glows), airco;
      // set(on, col): its colour while on, grey while off
      const glyph = (kind, x, y) => {
        const g = sv('g', { class: 'ef-part ef-glyph' }), box = sv('rect', { x: x - 11, y: y - 12, width: 22, height: 24, rx: 4 });
        let act = null;
        if (kind === 'airco') { box.setAttribute('y', y - 8); box.setAttribute('height', 16); box.setAttribute('x', x - 13); box.setAttribute('width', 26);
          act = sv('path', { d: 'M' + (x - 8) + ' ' + (y - 2) + ' h16 M' + (x - 8) + ' ' + (y + 3) + ' h16', class: 'ef-gl', fill: 'none' }); }
        else if (kind === 'electric') act = sv('path', { d: 'M' + (x - 7) + ' ' + (y + 6) + ' L' + (x - 3.5) + ' ' + (y - 6) + ' L' + x + ' ' + (y + 6) + ' L' + (x + 3.5) + ' ' + (y - 6) + ' L' + (x + 7) + ' ' + (y + 6), class: 'ef-gl ef-glow', fill: 'none' });
        else act = sv('path', { d: 'M' + x + ' ' + (y - 8) + ' C' + (x + 6) + ' ' + (y - 2) + ' ' + (x + 6) + ' ' + (y + 4) + ' ' + x + ' ' + (y + 7) + ' C' + (x - 6) + ' ' + (y + 4) + ' ' + (x - 5) + ' ' + (y - 2) + ' ' + x + ' ' + (y - 8) + ' Z', class: 'ef-gl ef-flame' });
        g.append(box, act);
        return { g, set: (on, col) => { const c = on ? col : th.meas; box.style.stroke = c; act.style.stroke = c;
          if (kind === 'fuel') act.style.fill = on ? alpha(col, 0.6) : 'none'; g.style.opacity = on ? '' : '0.6'; act.classList.toggle('still', !on); } };
      };
      // the heat sources that heat the room itself, in a row under the roof, each with its arrow into the room
      const roomSlot = (i) => U(200 + 30 * i, 118);
      const W = (f) => (this.data() || {}).meter;

      // -------- outdoor (above the heat pump)
      box(...O(0, -56), 'Outdoor air', 'out', (f) => fmtUD(f.t_air != null ? f.t_air : f.t_out, '°C'), { tip: (f) => ({ v: fmtUD(f.t_air != null ? f.t_air : f.t_out, '°C'), src: f.t_air != null ? T('The air at the outdoor unit: Open-Meteo + the learned local shift (') + (f.kind === 'now' ? T('corrected sensor') : f.kind === 'plan' ? 'forecast' : 'hourly') + ').' : T('Open-Meteo (forecast for now).') }) });
      box(...O(112, -56), 'Wind', 'wind_s', (f) => fmtUD(f.wind, 'km/h'), { tip: (f) => ({ v: fmtUD(f.wind, 'km/h'), src: f.kind === 'measured' ? T('Open-Meteo\'s history for that hour.') : T('Open-Meteo\'s forecast.') }) });
      box(...O(224, -56), 'Sun', 'irr', (f) => fmtUD(f.irr, 'W/m²'), { tip: (f) => ({ v: fmtUD(f.irr, 'W/m²'), src: f.kind === 'measured' ? T('Open-Meteo\'s history for that hour.') : T('Open-Meteo\'s forecast.') }) });
      box(...O(336, -56), 'Humidity', 'rh', (f) => f.rh == null ? '–' : Math.round(f.rh) + ' %', { tip: (f) => ({ v: f.rh == null ? null : Math.round(f.rh) + ' %', src: f.kind === 'measured' ? T('Open-Meteo\'s history for that hour.') : T('Open-Meteo\'s forecast.') }) });
      // the power limit at the electricity while one is in force (now: the live limit, schedules included; plan: the plan\'s per hour)
      const plT = sv('text', { x: O(262, 340)[0], y: O(0, 340)[1], class: 'ef-sub' });
      const plG = tipOn(sv('g', { class: 'ef-b ef-plim' }, plT), 'plim', (f) => ({ v: f.p_limit ? '≤ ' + EF_KW(f.p_limit) : null,
        src: f.kind === 'plan' ? T('The plan\'s power limit in this hour (setting and schedules): the heat pump\'s electricity stays under it.') : T('The power limit in force now (setting and schedules)') + (f.p_capped ? T(': it limits the compressor now.') : T('; it does not limit the compressor now.')) }));
      lay.labels.append(plG);
      ups.push((f) => { const on = num(f.p_limit) > 0; plG.style.display = on ? '' : 'none'; if (on) plT.textContent = L('Limit') + ' ' + EF_KW(f.p_limit) + (f.p_capped ? ' · ' + L('limiting') : ''); });

      // -------- the heat pump: fan, evaporator, expansion valve, compressor, condenser; the energy bands
      const hpSrc = (f, now, hist, plan) => src(f, { now, hist, plan });
      arrow([O(0, 200), O(116, 200), O(116, 284), O(244, 284)], 'air', C.air, (f) => f.air_kw, { head: 'rev', fine: true, revCol: C.heat, pill: O(0, 140), name: 'Air', nameFn: (v) => L(v < 0 ? 'Ice' : 'Air'),
        src: (f) => f.rev ? T('heat out of the water + electricity: melts the ice on the outdoor coil') : hpSrc(f, T('heat − electricity, from ') + corrNow, 'heat − electricity', 'planned heat − planned electricity') });
      arrow([O(244, 340), O(244, 284)], 'elec', C.elec, (f) => f.elec_kw, { head: false, fine: true, pill: O(258, 302), name: 'Electricity',
        src: (f) => hpSrc(f, 'the electricity sensor', 'the electricity', 'the fitted model\'s electricity for the planned heat') });
      // (in a defrost: cold water leaves the heat exchanger, the same way)
      arrow([O(244, 284), O(368, 284), O(368, 190), O(436, 190)], 'heat', C.heat, (f) => f.heat_kw, { fine: true, revCol: C.air, reverse: false, nameFn: (v) => L(v < 0 ? 'Cold' : 'Heat'), pill: O(nar ? 366 : 384, 152), pillTop: true, name: 'Heat',
        src: (f) => hpSrc(f, T('corrected flow × corrected ΔT') + (meter ? T(' (the heat meter)') : ''), 'the heat power (corrected)', 'planned heat into the water') });
      // the backup heater: electricity straight into the flow after the heat exchanger, while it is on
      const bhA = arrow(nar ? [O(410, 344), O(410, 196)] : [O(410, 278), O(410, 196)], 'bh', C.elec, (f) => f.kind === 'now' || f.kind === 'plan' ? f.bh_kw : null, { pill: nar ? O(256, 334) : O(428, 258), name: T('Backup heater'), approx: (f) => f.bh_how === 'setting',
        src: (f) => T(f.kind === 'plan' ? 'The plan\'s heat from the backup heater (mean of the hour).' : f.bh_how === 'meter' ? 'Measured by its own meter (Backup heater power).' : f.bh_how === 'total' ? 'Measured: your electricity meter while the compressor stands still (then the heater is nearly all it draws).' : 'On (HeishaMon). Its power is not measured: ~ the capacity set on the heat pump, else the Model\'s. What it really draws shows on your electricity meter.') + (f.hex != null && f.flow != null ? T(' Water from the heat exchanger ') + fxD(f.hex, 1) + T(' °C, after the heater ') + fxD(f.flow, 1) + ' °C.' : '') });
      bhA.classList.add('ef-glow');
      const P = lay.parts;
      // the refrigerant circuit: hot from the compressor to the expansion valve, cold from there back to the compressor
      // (rcol: while a defrost turns it round: hot from the compressor to the outdoor coil, cold from the plate heat exchanger)
      const ref = (pts, col, rcol = col) => { const d = 'M' + pts.map((q) => q.join(' ')).join(' L'); const b = sv('path', { d, class: 'ef-ref', stroke: col }); P.append(b); const m = sv('path', { d, class: 'ef-flow ef-rf', stroke: col }); P.append(m);
        ups.push((f) => { const hz = num(f.hz); m.style.animationDuration = hz > 1 ? (24 / (hz * 1.2)).toFixed(2) + 's' : '0s'; m.classList.toggle('still', !(hz > 1)); m.style.animationDirection = f.rev ? 'reverse' : '';
          for (const e of [b, m]) e.setAttribute('stroke', f.rev ? rcol : col); }); };
      ref([O(368, 96), O(258, 96)], C.heat, C.air); ref([O(230, 96), O(116, 96), O(116, 110)], C.air, C.heat); ref([O(116, 284), O(220, 284)], C.air, C.heat); ref([O(268, 284), O(368, 284), O(368, 270)], C.heat, C.air);
      // which way the refrigerant goes: compressor → condenser (up) → expansion valve → evaporator (down) → compressor
      const chev = (at, dir, col, rcol = col) => { const [x, y] = at, a = { l: 180, r: 0, u: -90, d: 90 }[dir], tr = 'translate(' + x + ' ' + y + ') rotate(' + a + ')';
        const c = sv('path', { d: 'M-5 -6 L3 0 L-5 6', class: 'ef-chev', stroke: col, transform: tr }); lay.labels.append(c);
        ups.push((f) => { c.setAttribute('transform', tr + (f.rev ? ' rotate(180)' : '')); c.setAttribute('stroke', f.rev ? rcol : col); }); };
      chev(O(312, 96), 'l', C.heat, C.air); chev(O(180, 96), 'l', C.air, C.heat); chev(O(116, 190), 'd', C.air, C.heat); chev(O(168, 284), 'r', C.air, C.heat);
      chev(O(312, 284), 'r', C.heat, C.air); chev(O(368, 190), 'u', C.heat, C.air);
      // fan and evaporator coil
      const fc = O(52, 200), blades = sv('g', { class: 'ef-spin' },
        ...[0, 72, 144, 216, 288].map((a) => sv('ellipse', { cx: fc[0], cy: fc[1] - 16, rx: 7, ry: 15, transform: 'rotate(' + a + ' ' + fc.join(' ') + ')' })));
      const spinAt = (e, c) => { e.style.transformBox = 'view-box'; e.style.transformOrigin = c[0] + 'px ' + c[1] + 'px'; }; spinAt(blades, fc);
      const fan = sv('g', { class: 'ef-part' }, sv('circle', { cx: fc[0], cy: fc[1], r: 36 }), blades, sv('circle', { cx: fc[0], cy: fc[1], r: 4, class: 'hub' }));
      // the outdoor fan's real speed is far too fast to follow: one turn per second at 600 rpm, without its speed sensor at a fixed pace while the compressor runs
      ups.push((f) => { const rpm = num(f.fan), run = rpm != null ? rpm > 1 : num(f.hz) > 1 && !f.defrost;
        blades.style.animationDuration = (rpm > 1 ? clamp(600 / rpm, 0.5, 4) : 1.5).toFixed(2) + 's'; blades.classList.toggle('still', !run); });
      P.append(tipOn(fan, 'fan', (f) => ({ v: f.fan != null ? fmtUD(f.fan, '') + ' rpm' : null, src: T('The outdoor fan draws the outdoor air through the coil.') })));
      const coil = sv('g', { class: 'ef-part' }, sv('rect', { x: O(104, 84)[0], y: O(104, 84)[1], width: 24, height: 212, rx: 5 }),
        ...[0, 1, 2, 3].map((i) => sv('line', { x1: O(109 + i * 5, 96)[0], y1: O(0, 96)[1], x2: O(109 + i * 5, 284)[0], y2: O(0, 284)[1], class: 'fin' })));
      P.append(tipOn(coil, 'air', (f) => ({ v: EF_KW2(f.rev && f.air_kw != null ? -f.air_kw : f.air_kw), src: f.rev ? T('The outdoor coil during a defrost: the hot refrigerant melts the ice on it.') : T('The evaporator (outdoor coil): the refrigerant takes heat from the outdoor air. ') + (f.kind === 'plan' ? T('Planned.') : T('Heat − electricity, measured.')) })));
      const vx = O(244, 96);
      const xvG = sv('g', { class: 'ef-part' });
      P.append(tipOn(xvG, 'xv',
        (f) => { const mx = this._xvMax, pc = f.xv != null && mx > 0 ? Math.round(clamp(100 * f.xv / mx, 0, 100)) : null;
          return { v: f.xv == null ? null : Math.round(f.xv) + ' ' + L('steps') + (pc != null ? ' · ' + pc + ' % ' + L('open') : ''),
            src: f.xv == null ? '' : T('Raw HeishaMon (Expansion valve, TOP142): the valve\'s opening in steps of its motor, 0 is closed; more steps, more refrigerant flow.')
              + (pc != null ? T(' % of the most open it was in the last 30 days (') + Math.round(mx) + ' steps).' : '') }; }));
      xvG.append(sv('polygon', { points: [[vx[0] - 14, vx[1] - 9], [vx[0] + 14, vx[1] + 9], [vx[0] + 14, vx[1] - 9], [vx[0] - 14, vx[1] + 9]].map((q) => q.join(',')).join(' ') }));
      // its opening right under it (live only: HeishaMon's reading)
      if (p.st(p.S('expansion_valve'))) { const xt = sv('text', { x: vx[0], y: vx[1] + 24, class: 'ef-sub', 'text-anchor': 'middle' }), xg = sv('g', { class: 'ef-b ef-k-xvl' }, xt);
        lay.labels.append(xg);
        ups.push((f) => { xg.style.display = f.kind === 'now' && f.xv != null ? '' : 'none'; const mx = this._xvMax;
          xt.textContent = f.xv == null ? '' : mx > 0 ? Math.round(clamp(100 * f.xv / mx, 0, 100)) + ' % ' + L('open') : Math.round(f.xv) + ' ' + L('steps'); }); }
      // the valve's range differs per Model (HeishaMon gives none): the most open it was in 30 days, read once per page
      if (p.st(p.S('expansion_valve')) && this._xvAsk == null && p.hass && p.hass.callWS) {
        const eid = p.S('expansion_valve'), now = Date.now();
        this._xvAsk = p.hass.callWS({ type: 'recorder/statistics_during_period', start_time: new Date(now - 30 * 86400e3).toISOString(),
          end_time: new Date(now).toISOString(), statistic_ids: [eid], period: 'day', types: ['max'] })
          .then((r) => { const vs = ((r || {})[eid] || []).map((x) => num(x.max)).filter((v) => v != null); this._xvMax = vs.length ? Math.max(...vs) : null; this.update(); })
          .catch(() => { this._xvMax = null; });
      }
      const cx = O(244, 284);
      const comp = sv('g', { class: 'ef-part' }, sv('circle', { cx: cx[0], cy: cx[1], r: 24 }), sv('path', { d: 'M' + (cx[0] - 20.8) + ' ' + (cx[1] - 12) + ' L' + (cx[0] + 23.2) + ' ' + (cx[1] - 6.2) + ' M' + (cx[0] - 20.8) + ' ' + (cx[1] + 12) + ' L' + (cx[0] + 23.2) + ' ' + (cx[1] + 6.2), class: 'ln' }));
      // its frequency right by it
      { const ht = sv('text', { x: cx[0], y: cx[1] - 32, class: 'ef-val', 'text-anchor': 'middle' }), hg = sv('g', { class: 'ef-b ef-k-hz' }, ht);
        lay.labels.append(tipOn(hg, 'hz', (f) => ({ v: fmtUD(f.hz, 'Hz'), src: f.kind === 'plan' ? T('Planned (the fitted model).') : f.kind === 'measured' ? T('The hourly mean (HeishaMon).') : T('Measured (HeishaMon).') })));
        ups.push((f) => { ht.textContent = idle(f) ? L('off') : fmtUD(f.hz, 'Hz'); }); }
      // powerful mode above the compressor (live)
      if (p.st(p.S('powerful_mode'))) { const pt = sv('text', { x: cx[0], y: cx[1] - 50, class: 'ef-sub', 'text-anchor': 'middle' }), pg = sv('g', { class: 'ef-b ef-k-powerful' }, pt);
        lay.labels.append(tipOn(pg, 'powerful', (f) => ({ v: f.powerful > 0 ? (f.powerful <= 3 ? f.powerful * 30 : f.powerful) + ' min' : L('off'), src: T('HeishaMon (Powerful mode time).') })));
        ups.push((f) => { pg.style.display = f.kind === 'now' && f.powerful > 0 ? '' : 'none'; pt.textContent = L('Powerful'); }); }
      const idle = (f) => num(f.hz) != null && f.hz <= 1 && !f.defrost;
      ups.push((f) => { const o = idle(f) ? '0.45' : ''; for (const e of [fan, coil, xvG, comp, cond]) e.style.opacity = o; });
      P.append(tipOn(comp, 'hz', (f) => ({ v: fmtUD(f.hz, 'Hz'), src: f.kind === 'plan' ? T('The plan\'s frequency for the planned heat (the fitted model).') : T('Measured (HeishaMon).') })));
      const cond = sv('g', { class: 'ef-part' }, sv('rect', { x: O(356, 84)[0], y: O(356, 84)[1], width: 24, height: 212, rx: 5 }),
        ...[0, 1, 2, 3].map((i) => sv('line', { x1: O(361 + i * 5, 96)[0], y1: O(0, 96)[1], x2: O(361 + i * 5, 284)[0], y2: O(0, 284)[1], class: 'fin' })));
      P.append(tipOn(cond, 'heat', (f) => ({ v: EF_KW2(f.heat_kw), src: f.rev ? T('The plate heat exchanger during a defrost: the refrigerant takes heat out of the heating water.') : 'The condenser (plate heat exchanger): the hot refrigerant gives its heat to the heating water.' })));
      // the heat pump's values
      box(...O(192, 164), 'COP', 'cop', (f) => f.cop == null ? '–' : fxD(f.cop, 1), { sub: (f) => f.kind === 'now' && f.cop15 != null ? T('15 min: ') + fxD(f.cop15, 1) : '',
        tip: (f) => ({ v: f.cop == null ? '–' : fxD(f.cop, 2), src: f.kind === 'plan' ? T('Planned heat ÷ planned electricity.') : T('Heat ÷ electricity, measured') + (f.kind === 'now' ? T(' now (the COP now sensor is the 15-minute mean).') : T(', the hourly means.')) }) });
      // a defrost, the one state the drawing does not show by itself: a label at the outdoor coil while it runs
      // (above the evaporator's name)
      const coilT = sv('text', { x: O(116, 74)[0], y: O(0, 74)[1], class: 'ef-sub', 'text-anchor': 'middle' }); lay.labels.append(coilT);
      ups.push((f) => { coilT.textContent = L(f.rev ? 'Outdoor coil' : 'Evaporator'); });
      { const dt = sv('text', { x: O(116, 58)[0], y: O(0, 58)[1], class: 'ef-lab', 'text-anchor': 'middle', text: L('Defrost') }), dg = sv('g', { class: 'ef-b ef-k-defrost' }, dt);
        lay.labels.append(tipOn(dg, 'defrost', () => ({ v: L('now'), src: T('HeishaMon: the unit is defrosting the outdoor coil (heat from the water melts the frost).') })));
        ups.push((f) => { dg.style.display = f.defrost ? '' : 'none'; }); }
      const quietTxt = (f) => f.kind === 'now' && f.quiet > 0 ? L('Quiet') + ' ' + f.quiet : '';
      if (p.st(p.S('fan_speed'))) box(...O(0, 252), 'Fan', 'fan', (f) => f.fan == null ? '–' : fxD(f.fan, 0) + ' rpm', { show: (f) => f.kind === 'now', sub: p.st(p.S('quiet_mode')) ? quietTxt : null });
      else if (p.st(p.S('quiet_mode'))) { const qt = sv('text', { x: fc[0], y: fc[1] + 54, class: 'ef-sub', 'text-anchor': 'middle' }), qg = sv('g', { class: 'ef-b ef-k-quiet' }, qt);
        lay.labels.append(tipOn(qg, 'quiet', (f) => ({ v: f.quiet > 0 ? String(f.quiet) : L('off'), src: T('HeishaMon (Quiet mode level, 0 to 3).') })));
        ups.push((f) => { qt.textContent = quietTxt(f); }); }
      const hpU = ((p.st(p.S('high_pressure')) || {}).attributes || {}).unit_of_measurement || '', hpTxt = (f) => f.hp == null ? '' : fxD(f.hp, 1) + (hpU ? ' ' + hpU : '');
      // the hot gas: the refrigerant from the compressor to the condenser, a label on that pipe as the liquid line's (with the high pressure)
      const hasDis = !!p.st(p.S('discharge_temp')), hasHp = !!p.st(p.S('high_pressure')), hasGas = hasDis || hasHp;   // (its label takes the evaporator outlet's place in a defrost)
      if (hasDis || hasHp) { const gt = sv('text', { x: O(316, 244)[0], y: O(0, 244)[1], class: 'ef-sub', 'text-anchor': 'middle' }), gt2 = sv('text', { x: O(316, 258)[0], y: O(0, 258)[1], class: 'ef-sub', 'text-anchor': 'middle' }), gg = sv('g', { class: 'ef-b ef-k-dis' }, gt, gt2);
        lay.labels.append(tipOn(gg, hasDis ? 'dis' : 'hp', (f) => ({ v: [f.dis != null ? fmtUD(f.dis, '°C') : null, hpTxt(f) || null].filter(Boolean).join(', '),
          src: T('Raw HeishaMon: ') + (hasDis ? T('the compressor\'s discharge temperature') : '') + (hasDis && hasHp ? ' and ' : '') + (hasHp ? T('the high pressure, which rises with the flow temperature: the compressor works harder') : '') + '.' })));
        ups.push((f) => { for (const [e, y] of [[gt, 244], [gt2, 258]]) { const at = f.rev ? O(176, y + 4) : O(316, y); e.setAttribute('x', at[0]); e.setAttribute('y', at[1]); }   // the hot side
          gg.style.display = f.kind === 'now' && (f.dis != null || f.hp != null) ? '' : 'none';
          gt.textContent = hasDis ? L('Hot gas') + ' ' + fmtUD(f.dis, '°C') : L('High pressure'); gt2.textContent = f.hp != null ? hpTxt(f) : ''; }); }
      // the water leaving the heat exchanger (before the backup heater): a label above the condenser
      if (p.st(p.S('hex_outlet'))) { const xt = sv('text', { x: O(364, 58)[0], y: O(0, 58)[1], class: 'ef-sub', 'text-anchor': 'middle' }), xt2 = sv('text', { x: O(364, 72)[0], y: O(0, 72)[1], class: 'ef-sub', 'text-anchor': 'middle' }), xg = sv('g', { class: 'ef-b ef-k-hex' }, xt, xt2);
        lay.labels.append(tipOn(xg, 'hex', (f) => ({ v: fmtUD(f.hex, '°C'), src: 'Raw HeishaMon (Main hex outlet): the water leaving the heat exchanger, before the backup heater; the flow temperature is measured after it.' })));
        ups.push((f) => { xg.style.display = f.kind === 'now' && f.hex != null ? '' : 'none'; xt.textContent = L('Exchanger'); xt2.textContent = fmtUD(f.hex, '°C'); }); }
      // the liquid line: the refrigerant from the condenser to the expansion valve
      if (p.st(p.S('inside_pipe'))) { const lt = sv('text', { x: O(306, 88)[0], y: O(0, 88)[1], class: 'ef-sub', 'text-anchor': 'middle' }), lg = sv('g', { class: 'ef-b ef-k-liq' }, lt);
        lay.labels.append(tipOn(lg, 'liq', (f) => ({ v: fmtUD(f.liq, '°C'), src: 'Raw HeishaMon (Inside pipe).' })));
        ups.push((f) => { lg.style.display = f.kind === 'now' && f.liq != null ? '' : 'none'; lt.textContent = L(f.rev ? 'Inside pipe' : 'Liquid') + ' ' + fmtUD(f.liq, '°C'); }); }
      // the evaporator outlet: the refrigerant from the evaporator to the compressor, a label on that pipe
      if (p.st(p.S('eva_outlet'))) { const et = sv('text', { x: O(176, 248)[0], y: O(0, 248)[1], class: 'ef-sub', 'text-anchor': 'middle' }), et2 = sv('text', { x: O(176, 262)[0], y: O(0, 262)[1], class: 'ef-sub', 'text-anchor': 'middle' }), eg = sv('g', { class: 'ef-b ef-k-eva' }, et, et2);
        lay.labels.append(tipOn(eg, 'eva', (f) => ({ v: fmtUD(f.eva, '°C'), src: 'Raw HeishaMon (Eva outlet).' })));
        ups.push((f) => { eg.style.display = f.kind === 'now' && f.eva != null && !(f.rev && hasGas) ? '' : 'none'; et.textContent = L('Evaporator out'); et2.textContent = fmtUD(f.eva, '°C'); }); }
      // the outdoor pipe (the outdoor coil's refrigerant pipe, by which the unit defrosts): a label on the line from the expansion valve to the evaporator
      if (p.st(p.S('outdoor_pipe'))) { const ol = (y) => sv('text', { x: O(178, y)[0], y: O(0, y)[1], class: 'ef-sub', 'text-anchor': 'middle' }), ot = ol(112), ot1 = ol(126), ot2 = ol(140), og = sv('g', { class: 'ef-b ef-k-pipe' }, ot, ot1, ot2);
        lay.labels.append(tipOn(og, 'pipe', (f) => ({ v: fmtUD(f.pipe, '°C'), src: 'Raw HeishaMon (Outside pipe): the outdoor coil\'s refrigerant pipe sensor; Panasonic does not publish exactly where it sits.' })));
        ups.push((f) => { og.style.display = f.kind === 'now' && f.pipe != null ? '' : 'none'; ot.textContent = L('Outdoor pipe'); ot1.textContent = fmtUD(f.pipe, '°C');
          ot2.textContent = f.defrost ? L('defrosting') : f.pipe != null && f.pipe < 0 ? L('frost possible') : ''; }); }
      const bz = O(228, 322); P.append(sv('path', { d: 'M' + (bz[0] + 3) + ' ' + bz[1] + ' l-5 9 h5 l-3 8 l8 -11 h-5 l3 -6 z', class: 'ef-bolt' }));

      // -------- the water loop: flow to the house, return to the heat pump, the pump; the hot-water tank
      const flowT = (f) => f.flow, retT = (f) => f.ret, lpm = (f) => f.lpm;
      const mx = (G.hx + 380 + G.ux) / 2, R0y = U(0, 158)[1];
      // the water as Panasonic pipes it: return -> pump -> condenser -> flow, measured (inlet, outlet, flow rate) in the unit;
      // after it the three-way valve sends the flow to the house or to the tank, and both returns meet again before the pump
      const tankOn = (f) => !!f.tank || (num(f.dhw_kw) || 0) > 0.3, houseOn = (f) => !(dhwShown && tankOn(f));
      let shFlow, shRet, hFlow, hRet, tFlow, tRet, bxFlow, bxRet, bxLpm, pumpAt, vt, dhwAt, tLabAt, onLabAt;
      if (!nar) {
        vt = U(47, 214); const tee = U(47, 300);
        shFlow = [O(380, 190), [G.ux - 20, G.hy + 190], [G.ux - 20, vt[1]], vt]; hFlow = [vt, U(76, 214)];
        hRet = [U(76, 300), tee]; shRet = [tee, [G.hx + 410, tee[1]], O(410, 270), O(380, 270)];
        dhwAt = [vt[0] - 13, vt[1] + 54]; tFlow = [vt, [vt[0], dhwAt[1] - 34]]; tRet = [[vt[0], dhwAt[1] + 6], tee];
        bxFlow = [G.hx + 506, G.hy + 126]; bxLpm = [G.hx + 440, G.hy + 208]; bxRet = [G.hx + 430, G.uy + 310]; pumpAt = O(410, 285);
        tLabAt = U(28, 192).concat('start'); onLabAt = U(28, 178);
      } else {
        vt = O(385, 370); const tee = O(385, 446);
        shFlow = [O(380, 190), O(460, 190), O(460, 370), vt]; hFlow = [vt, O(82, 370), U(82, 206)];
        hRet = [U(98, 206), O(98, 446), tee]; shRet = [tee, O(448, 446), O(448, 270), O(380, 270)];
        dhwAt = [vt[0] - 13, vt[1] + 48]; tFlow = [vt, [vt[0], dhwAt[1] - 34]]; tRet = [[vt[0], dhwAt[1] + 6], tee];
        bxFlow = O(0, 378); bxRet = O(112, 378); bxLpm = O(224, 378); pumpAt = O(448, 350);
        tLabAt = [dhwAt[0] + 32, dhwAt[1] - 4, 'start']; onLabAt = [dhwAt[0] + 32, dhwAt[1] - 18];
      }
      const hLpm = (f) => houseOn(f) ? f.lpm : 0, tLpm = (f) => tankOn(f) ? f.lpm : 0;
      if (dhwShown) { pipe(tRet, retT, tLpm, tankOn); pipe(tFlow, flowT, tLpm, tankOn); }
      else { hFlow = [shFlow[shFlow.length - 2], ...hFlow]; shFlow = shFlow.slice(0, -1); }
      pipe(shRet, retT, lpm); pipe(hRet, retT, hLpm, houseOn); pipe(hFlow, flowT, hLpm, houseOn); pipe(shFlow, flowT, lpm);
      const imp = sv('g', { class: 'ef-spin' },
        ...[0, 120, 240].map((a) => sv('path', { d: 'M' + pumpAt[0] + ' ' + pumpAt[1] + ' l0 -8 q4 1 5 4', class: 'ln', transform: 'rotate(' + a + ' ' + pumpAt.join(' ') + ')' })));
      spinAt(imp, pumpAt);
      ups.push((f) => { const q = num(f.lpm); imp.style.animationDuration = (q > 0.5 ? clamp(12 / q, 0.4, 4) : 1).toFixed(2) + 's'; imp.classList.toggle('still', !(q > 0.5)); });
      const pmp = sv('g', { class: 'ef-part' }, sv('circle', { cx: pumpAt[0], cy: pumpAt[1], r: 12 }), imp);
      P.append(tipOn(pmp, 'lpm', (f) => ({ v: fmtUD(f.lpm, 'l/min'), src: 'The circulation pump.' })));
      const wsrc = (f, what) => f.kind === 'plan' ? T('Planned.') : (f.kind === 'measured' ? T('The hourly mean of ') : T('Measured now: ')) + (W() ? T('the heat meter\'s ') + T(what) : p.waterLabel(what).toLowerCase()) + '.';
      box(...bxFlow, W() ? T('Flow temperature (meter)') : T('Flow'), 'flow', (f) => fmtUD(f.flow, '°C'), { sub: (f) => f.flow != null && f.ret != null ? T('spread') + ' ' + fxD(f.flow - f.ret, 1) + ' K' : '', swatch: C.heat, revSwatch: C.air,
        tip: (f) => ({ v: fmtUD(f.flow, '°C'), src: wsrc(f, 'flow temperature') + (f.flow != null && f.ret != null ? T(' Spread (flow − return): ') + fxD(f.flow - f.ret, 1) + ' K.' : '') }) });
      box(...bxRet, W() ? T('Return (meter)') : T('Return'), 'ret', (f) => fmtUD(f.ret, '°C'), { swatch: C.air, revSwatch: C.heat, tip: (f) => ({ v: fmtUD(f.ret, '°C'), src: wsrc(f, 'return temperature') }) });
      box(...bxLpm, W() ? T('Flow rate (meter)') : T('Pump flow'), 'lpm', (f) => fmtUD(f.lpm, 'l/min'), { tip: (f) => ({ v: fmtUD(f.lpm, 'l/min'), src: f.kind === 'plan' ? T('The flow the pump steering is expected to set.') : wsrc(f, 'flow rate') }) });
      if (dhwShown) {
      // the three-way valve after the unit: the water goes to the house or to the tank (not both); the tank's pipes carry
      // the same water the unit measures (its outlet there, its return the unit's inlet)
      // drawn as a disc with an arrow that points where the water goes: along the house pipe, or down to the tank
      const dirTo = (q) => Math.atan2(q[1] - vt[1], q[0] - vt[0]) * 180 / Math.PI, angH = dirTo(hFlow[1]), angT = dirTo(tFlow[1]);
      const vArrow = sv('path', { d: 'M' + (vt[0] - 5) + ' ' + vt[1] + ' H' + (vt[0] + 3) + ' M' + (vt[0] + 7) + ' ' + vt[1] + ' l-6 -4.5 v9 Z', class: 'ef-varrow', 'stroke-width': 2, 'stroke-linejoin': 'round' });
      const valve = sv('g', { class: 'ef-part ef-valve' }, sv('circle', { cx: vt[0], cy: vt[1], r: 10 }), vArrow);
      P.append(tipOn(valve, 'dhw', (f) => ({ v: tankOn(f) ? T('to the tank') : T('to the house'), src: T('The three-way valve sends the heated water to the house or to the hot-water tank.') })));
      ups.push((f) => { const on = tankOn(f), col = on ? C.dhw : C.heat; vArrow.setAttribute('transform', 'rotate(' + (on ? angT : angH) + ' ' + vt.join(' ') + ')');
        vArrow.setAttribute('stroke', col); vArrow.setAttribute('fill', col); });
      const tank = sv('g', { class: 'ef-part ef-tank' }, sv('rect', { x: dhwAt[0], y: dhwAt[1] - 34, width: 26, height: 40, rx: 8 }));
      const tankLab = sv('text', { x: tLabAt[0], y: tLabAt[1], class: 'ef-sub', 'text-anchor': tLabAt[2], text: 'DHW' });
      // the tank temperature in the tank (HeishaMon TOP10, ADR-0012): live only, empty without the source
      const tankT = sv('text', { x: onLabAt[0], y: onLabAt[1], class: 'ef-pl ef-tank-t', text: '' });   // the tank temperature, next to it
      // the run mode that is set (read only, ADR-0012 decision 10: DHW capacity mode / Smart DHW), under the tank
      const tankM = sv('text', { x: tLabAt[0], y: tLabAt[1] + 12, class: 'ef-sub ef-tank-m', 'text-anchor': tLabAt[2], text: '' });
      const modeNow = (f) => !f.tank_mode ? '' : T(' Run mode: ') + f.tank_mode + '.' + (/variable/i.test(f.tank_mode) ? T(' Variable: a run at low power that fits under a power limit, but the house waits about twice as long.')
        : /standard/i.test(f.tank_mode) ? T(' Standard: a short run at high power, for a short cheap window.') : '');
      const tankNow = (f) => (num(f.tank_temp) == null ? '' : T(' The tank: ') + fxD(f.tank_temp, 0) + ' °C' + (num(f.tank_target) != null ? T(', its target ') + fxD(f.tank_target, 0) + ' °C' : '') + '.') + modeNow(f);
      // the tank's electric heater: the external heater, or the backup heater while the valve is on the tank (live)
      const tH = sv('path', { d: 'M' + (dhwAt[0] + 5) + ' ' + (dhwAt[1] + 1) + ' L' + (dhwAt[0] + 9) + ' ' + (dhwAt[1] - 5) + ' L' + (dhwAt[0] + 13) + ' ' + (dhwAt[1] + 1) + ' L' + (dhwAt[0] + 17) + ' ' + (dhwAt[1] - 5) + ' L' + (dhwAt[0] + 21) + ' ' + (dhwAt[1] + 1), class: 'ef-gl ef-glow', fill: 'none', stroke: C.elec });
      const tankHeat = (f) => f.kind === 'now' && (f.ext_heat || (f.heater && tankOn(f)));
      const tHg = sv('g', { class: 'ef-b ef-k-tankheat' }, tH); lay.labels.append(tipOn(tHg, 'tankheat', (f) => ({ v: tankHeat(f) ? L('on') : L('off'), src: f.ext_heat ? T('HeishaMon: the external heater is on.') : T('HeishaMon: the backup heater is on, with the three-way valve on the tank.') })));
      ups.push((f) => { tHg.style.display = tankHeat(f) ? '' : 'none'; });
      if (p.st(p.S('sterilization'))) { const st = sv('text', nar ? { x: tLabAt[0], y: tLabAt[1] + 24, class: 'ef-sub', 'text-anchor': tLabAt[2] } : { x: onLabAt[0], y: onLabAt[1] - 16, class: 'ef-sub' }), sg = sv('g', { class: 'ef-b ef-k-steril' }, st);
        lay.labels.append(tipOn(sg, 'steril', (f) => ({ v: L('now'), src: T('HeishaMon (Sterilization state).') + tankNow(f) })));
        ups.push((f) => { sg.style.display = f.kind === 'now' && f.steril ? '' : 'none'; st.textContent = L('Sterilising'); }); }
      const cx = dhwAt[0] + 13, ct = dhwAt[1] - 34, coilD = 'M' + cx + ' ' + ct + ' L' + [[cx - 8, ct + 6], [cx + 8, ct + 12], [cx - 8, ct + 18], [cx + 8, ct + 24], [cx - 8, ct + 30], [cx, ct + 34], [cx, ct + 40]].map((q) => q.join(' ')).join(' L');
      const coil = sv('path', { d: coilD, class: 'ef-pipe ef-coil', fill: 'none' }), coilDots = sv('path', { d: coilD, class: 'ef-flow', fill: 'none' });
      ups.push((f) => { const on = tankOn(f), t = num(f.flow), col = !on || t == null ? th.meas : ramp(t, 18, 34, [PAL.plan2, th.meas, PAL.low]), q = on ? num(f.lpm) : 0;
        coil.setAttribute('stroke', col); coilDots.setAttribute('stroke', col); coilDots.style.display = on ? '' : 'none';
        coilDots.style.animationDuration = q > 0.5 ? (24 / (q * 4)).toFixed(2) + 's' : '0s'; coilDots.classList.toggle('still', !(q > 0.5)); });
      tank.append(coil, coilDots, tankLab, tankT, tankM); P.append(tipOn(tank, 'dhw', (f) => ({ v: f.dhw_kw > 0.05 ? EF_KW(f.dhw_kw) : T('not now'), src: (f.kind === 'plan' ? (num(f.dhw_kw) > 0.05 ? (((p.ws.tank || {}).steer || {}).on ? T('A planned Tank run (Plan hot water starts it).') : T('A planned Tank run (shown only: Plan hot water does not start it).')) : f.tank_temp != null ? T('No Tank run planned in this hour.') : T('The plan does not plan the hot water.')) : T('The hot water heat power (corrected).')) + tankNow(f) })));
      ups.push((f) => { const on = tankOn(f); tank.firstChild.style.fill = on ? alpha(C.dhw, 0.55) : '';   // a style: the part's CSS fill wins over an attribute
        tank.firstChild.setAttribute('stroke', on ? C.dhw : th.meas);
        tankT.textContent = num(f.tank_temp) == null ? '' : fxD(f.tank_temp, 1) + ' °C'; tankM.textContent = f.tank_mode || ''; });
      }
      const hk = p.srcKind(), roomSrc = hk === 'pellet_stove' || hk === 'airco', hGlyph = { electric_element: 'electric', airco: 'airco' }[hk] || 'fuel';
      const bkw = (f) => f.boiler_kw != null ? f.boiler_kw : (f.house || {}).boiler_kw;
      const hybOn = (f) => f.kind === 'now' && f.boiler_on != null ? f.boiler_on : (num(bkw(f)) || 0) > 0.05;
      const hybSrc = (f) => f.kind === 'plan' ? T('Planned.') : f.kind === 'measured' ? T('The planned heat of that hour (the integration\'s own record).') : f.boiler_real ? T('Now; on or off from its activity sensor, the heat planned.') : T('Now, as planned.');
      const hybGlyph = (x, y) => { const gl = glyph(hGlyph, x, y); lay.labels.append(tipOn(gl.g, 'hybrid', (f) => ({ v: hybOn(f) ? EF_KW(bkw(f)) : L('off'), src: hybSrc(f) })));
        ups.push((f) => gl.set(hybOn(f), C.hybrid)); };
      if (hyb && !roomSrc) {                       // in the water circuit: its heat into the flow
        arrow(nar ? [O(-40, 330), O(-14, 330)] : [[mx - 30, G.hy + 120], [mx - 30, G.hy + 186]], 'hybrid', C.hybrid, bkw,
          { pill: nar ? O(0, 324) : [mx - 4, G.hy + 88], name: SRC.name, src: hybSrc });
        if (!nar) hybGlyph(mx - 20, G.hy + 100);
      }
      if (hyb && roomSrc) {                        // a room heater: its heat straight into the room
        const [sx, sy] = roomSlot(0);
        arrow([[sx, sy + 14], [sx, R0y]], 'hybrid', C.hybrid, bkw, { src: hybSrc, layer: lay.bands });
        hybGlyph(sx, sy);
      }
      // the other heat sources, live: one glyph each with its arrow into the room; one heating only its own room in a dashed corner, no arrow
      const OK = { electric: 'electric', airco: 'airco', fuel: 'fuel' }, oSrcs = (p.attr('other_heat').sources || []).slice(0, roomSrc && hyb ? 2 : 3);
      oSrcs.forEach((o, i) => {
        const [sx, sy] = roomSlot(i + (roomSrc && hyb ? 1 : 0)), col = PAL.other[i % PAL.other.length], gl = glyph(OK[o.kind] || 'electric', sx, sy);
        const cur = (f) => (f.others || []).find((x) => x.id === o.id) || {};
        const own = sv('rect', { x: sx - 15, y: sy - 16, width: 30, height: 32, rx: 3, class: 'ef-own' }); gl.g.append(own);
        lay.labels.append(tipOn(gl.g, 'osrc', (f) => { const c = cur(f); return { v: o.name + ': ' + (c.own_room_now ? T('on, heats only its own room') : c.on ? (c.heat_kw != null ? EF_KW(c.heat_kw) : L('on')) : c.how === 'fading' || (c.how === 'temperature' && c.heat_kw > 0.05) ? T('off, still giving ') + EF_KW(c.heat_kw) : L('off')),
          src: c.own_room_now ? T('Set to heat only its own room: the plan leaves its heat out and heats the rest of the house.') : T('Observed (sensor.wpo_other_heat).') }; }));
        arrow([[sx, sy + 14], [sx, R0y]], 'osrc', col, (f) => { const c = cur(f); return f.kind === 'now' && c.on && !c.own_room_now ? c.heat_kw : null; }, { layer: lay.bands, src: () => T('Observed (sensor.wpo_other_heat).') });
        ups.push((f) => { const c = cur(f); gl.g.style.display = f.kind === 'now' ? '' : 'none'; gl.set(!!c.on, col); own.style.display = c.own_room_now ? '' : 'none'; });
      });
      const perSrc = oSrcs.length > 0;

      // -------- the house: emitters, the room, the heat stored, the losses, sun and people
      const hs = sv('g', { class: 'ef-house' },
        sv('polygon', { points: [U(6, 86), U(220, 12), U(434, 86)].map((q) => q.join(',')).join(' '), class: 'roof' }),
        sv('rect', { x: U(24, 86)[0], y: U(0, 86)[1], width: 392, height: 246, rx: 4, class: 'walls' }));
      P.append(hs);
      const rad = sv('g', { class: 'ef-part' }, sv('rect', { x: U(76, 206)[0], y: U(0, 206)[1], width: 28, height: 104, rx: 5 }),
        ...[0, 1, 2].map((i) => sv('line', { x1: U(83 + i * 7, 212)[0], y1: U(0, 212)[1], x2: U(83 + i * 7, 304)[0], y2: U(0, 304)[1], class: 'fin' })));
      P.append(tipOn(rad, 'emit', (f) => ({ v: EF_KW(f.house ? f.house.emit_kw : f.house_kw), src: f.kind === 'now' ? (f.emit_from === 'radiators' ? T('The emitter law on the corrected water temperatures (HeishaOpt\'s water node).') : T('The house heat power (corrected).')) : f.kind === 'plan' ? T('The planned heat into the water, about what the emitters give over the hour.') : T('The house heat power, hourly mean (corrected).') })));
      const hc = (p.hass && p.hass.config) || {}, lat = num(hc.latitude) ?? 52, lon = num(hc.longitude) ?? 5;
      const roofY = (x) => 86 - 74 * (1 - Math.min(1, Math.abs(x - 220) / 214));
      const sunAt = (f) => {
        const t = f.kind === 'now' || isoS(f.ts) == null ? Date.now() / 1000 : isoS(f.ts) + 1800, sp = sunPos(t, lat, lon);
        // east → west across the drawing, through the noon direction (south; north on the southern hemisphere)
        const rel = lat >= 0 ? ((sp.az - 180 + 540) % 360) - 180 : -(((sp.az + 180) % 360) - 180);
        const x = 220 + clamp(rel, -120, 120) * 4 / 3, y = Math.max(nar ? -10 : -44, roofY(x) - 26 - clamp(sp.el, 0, 60) * (nar ? 0.3 : 1));
        return { x: G.ux + x, y: G.uy + y, el: sp.el };
      };
      const sunC = U(30, 34);
      const sunG = sv('g', { class: 'ef-sunglyph' }, sv('circle', { cx: sunC[0], cy: sunC[1], r: 10, fill: C.sun, stroke: 'none' }),
        ...[0, 45, 90, 135, 180, 225, 270, 315].map((a) => { const r = a * Math.PI / 180; return sv('line', { x1: sunC[0] + 14 * Math.cos(r), y1: sunC[1] + 14 * Math.sin(r), x2: sunC[0] + 19 * Math.cos(r), y2: sunC[1] + 19 * Math.sin(r), stroke: C.sun, 'stroke-width': 2.5, 'stroke-linecap': 'round' }); }));
      P.append(tipOn(sunG, 'irr', (f) => { const sa = sunAt(f); return { v: fmtUD(f.irr, 'W/m²'), src: T('Open-Meteo. The sun ') + Math.round(sa.el) + T('° above the horizon; drawn by its direction, east on the left and west on the right.') }; }));
      ups.push((f) => { const sa = sunAt(f); sunG.setAttribute('transform', 'translate(' + (sa.x - sunC[0]).toFixed(1) + ' ' + (sa.y - sunC[1]).toFixed(1) + ')'); });
      // below the horizon the sun is gone and the moon shows (dimmed by the clouds when the hour's weather is known)
      const [moX, moY] = U(330, -26), moon = sv('path', { d: 'M' + moX + ' ' + (moY - 11) + ' a11 11 0 1 0 9 17 a9 9 0 1 1 -9 -17 Z', class: 'ef-moon' });
      P.append(moon);
      ups.push((f) => { const night = sunAt(f).el < 0, cl = f.sky ? num(f.sky.cloud) : null;
        sunG.style.display = night ? 'none' : ''; moon.style.display = night ? '' : 'none'; moon.setAttribute('fill', th.meas);
        moon.setAttribute('opacity', (cl == null ? 0.8 : 0.3 + 0.55 * (1 - clamp(cl, 0, 100) / 100)).toFixed(2)); });
      ups.push((f) => { const ir = num(f.irr) || 0, c = ir > 5 ? C.sun : th.meas; sunG.style.opacity = sunAt(f).el < 0 ? '0.3' : ir > 5 ? (0.55 + 0.45 * clamp(ir / 300, 0, 1)).toFixed(2) : '0.45';
        const rays = ir > 60 && sunAt(f).el > 0 && !(EF_WX.get() && f.sky && num(f.sky.cloud) >= 85);   // rays that shine: the sun out, not behind a closed cloud deck
        for (const e of sunG.children) { if (e.tagName === 'circle') e.setAttribute('fill', c); else { e.setAttribute('stroke', c); e.classList.toggle('ef-ray', rays); } } });
      // the wind, outside the house as the sun: three gusts, in the wind loss's colour, grey when calm, stronger with more wind
      const windC = U(420, 36);
      const windG = sv('g', { class: 'ef-windglyph', transform: 'translate(' + windC[0] + ' ' + windC[1] + ')' },
        ...['M-16 -8 H6 a5 5 0 1 0 -5 -5', 'M-20 0 H12', 'M-14 8 H8 a5 5 0 1 1 -5 5'].map((d) => sv('path', { d, fill: 'none', stroke: C.wind, 'stroke-width': 2.5, 'stroke-linecap': 'round' })));
      P.append(tipOn(windG, 'wind_s', (f) => ({ v: fmtUD(f.wind, 'km/h'), src: f.kind === 'measured' ? T('Open-Meteo\'s history for that hour.') : T('Open-Meteo\'s forecast.') })));
      for (const e of windG.children) { e.setAttribute('stroke-dasharray', '22 8'); e.classList.add('ef-gust'); }
      ups.push((f) => { const w = num(f.wind) || 0, c = w >= 3 ? C.wind : th.meas; windG.style.opacity = w >= 3 ? (0.55 + 0.45 * clamp(w / 40, 0, 1)).toFixed(2) : '0.45';
        for (const e of windG.children) { e.setAttribute('stroke', c); e.style.animationDuration = (w >= 3 ? clamp(40 / w, 0.6, 4) : 1).toFixed(2) + 's'; e.classList.toggle('still', w < 3); } });
      // -------- the weather (Open-Meteo's weather code, rain, snowfall, cloud cover and visibility of the hour; issue #32): clouds
      // over the house, drifting with the wind; rain or snow falling onto the roof, slanted by the wind; fog; snow on the roof; a
      // flash in a thunderstorm; the moon at night; frost on the outdoor coil when the air is near 0 °C and wet (the weather of
      // defrosts). Drawn only; the plan does not use it. Without the hour's weather (older hours) nothing is drawn.
      const wxBack = sv('g', { class: 'ef-wx' }), wxFront = sv('g', { class: 'ef-wx' }), frostG = sv('g', { class: 'ef-wx ef-frost' }), wxSun = sv('g', { class: 'ef-wx' });
      // the layers: wxBack under everything; wxFront (snow on the roof and ground, lightning) and the frost under the value
      // pills (lay.bands) and the labels, so every value stays readable in any weather; only the cloud in front of the sun
      // (wxSun) is over the parts, as the sun glyph is one
      svg.insertBefore(wxBack, svg.firstChild); lay.bands.prepend(wxFront, frostG); P.append(wxSun);
      // -------- the season, by the date of the hour shown: a Christmas tree in the house from 1 to 26 December, fireworks
      // in the sky on 31 December and 1 January (the lights twinkle and the rockets burst only with Animate on)
      const dayOf = (f) => { const t = f.kind === 'now' || isoS(f.ts) == null ? Date.now() : isoS(f.ts) * 1000, d = new Date(globalThis.HEISHAOPT_DATE || t);
        return [d.getMonth() + 1, d.getDate()]; };
      // a string of lights along the roof (they twinkle with Animate on)
      const tree = sv('g', { class: 'ef-xmas' }), BULB = ['#ef5350', '#ffd54f', '#42a5f5', '#ec407a', '#66bb6a'];
      const eave = [U(10, 90), U(220, 16), U(430, 90)], along = (t) => { const [a, b] = t < .5 ? [eave[0], eave[1]] : [eave[1], eave[2]], u = t < .5 ? t * 2 : t * 2 - 1;
        return [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u]; };
      const wire = []; for (let k = 0; k <= 40; k++) { const [x, y] = along(k / 40); wire.push([x, y + 3 + 2.5 * Math.sin(k / 40 * Math.PI * 22)]); }
      tree.append(sv('path', { d: 'M' + wire.map((q) => q.map((v) => v.toFixed(1)).join(' ')).join(' L'), fill: 'none', stroke: '#455a64', 'stroke-width': 1 }));
      for (let k = 1; k < 22; k++) { const [x, y] = along(k / 22);
        tree.append(sv('circle', { cx: x, cy: y + 6, r: 2.6, fill: BULB[k % BULB.length], class: 'ef-bulb', style: 'animation-delay: ' + (k * 0.41 % 1.6).toFixed(2) + 's' })); }
      lay.labels.append(tree);
      // Santa and his reindeer across the sky, only with Animate on
      const santa = sv('g', { class: 'ef-santa' }), sy = U(0, nar ? -34 : -12)[1], deer = (x) => sv('g', {},
        sv('ellipse', { cx: x, cy: sy, rx: 9, ry: 4.5, fill: '#8d6e63' }), sv('path', { d: `M${x - 7} ${sy - 2} l-5 -5 M${x - 6} ${sy + 3} l-3 6 M${x + 5} ${sy + 3} l3 6`, stroke: '#8d6e63', 'stroke-width': 2, 'stroke-linecap': 'round' }),
        sv('circle', { cx: x - 12, cy: sy - 7, r: 3, fill: '#8d6e63' }), sv('path', { d: `M${x - 11} ${sy - 10} l2 -5 m-2 5 l-2 -5`, stroke: '#a1887f', 'stroke-width': 1.3, fill: 'none' }));
      const sx = 0;
      santa.append(deer(sx - 40), deer(sx - 16),
        sv('circle', { cx: sx - 55, cy: sy - 7, r: 2, fill: '#ef5350' }),   // the leading reindeer's red nose
        // the sleigh, flying left: the runners curl up at the front, the high back behind Santa
        sv('path', { d: `M${sx - 31} ${sy - 1} Q${sx - 2} ${sy + 3} ${sx + 28} ${sy - 7}`, stroke: '#bcaaa4', 'stroke-width': 1, fill: 'none' }),   // the reins to Santa's hands
        sv('path', { d: `M${sx + 20} ${sy + 6} v4 M${sx + 38} ${sy + 6} v4 M${sx + 50} ${sy + 10} H${sx + 14} q-8 0 -7 -6 q1 -4 4 -2`, stroke: '#ffd54f', 'stroke-width': 1.6, fill: 'none', 'stroke-linecap': 'round' }),
        sv('path', { d: `M${sx + 12} ${sy - 2} L${sx + 38} ${sy - 2} L${sx + 40} ${sy - 14} Q${sx + 41} ${sy - 18} ${sx + 45} ${sy - 17} L${sx + 48} ${sy - 16} L${sx + 47} ${sy - 6} Q${sx + 46} ${sy + 6} ${sx + 34} ${sy + 6} L${sx + 18} ${sy + 6} Q${sx + 12} ${sy + 6} ${sx + 12} ${sy - 2} Z`, fill: '#c62828' }),
        sv('path', { d: `M${sx + 14} ${sy + 1} H${sx + 45}`, stroke: '#ffd54f', 'stroke-width': 1.2 }),
        sv('circle', { cx: sx + 32, cy: sy - 6, r: 6, fill: '#d32f2f' }), sv('rect', { x: sx + 26.5, y: sy - 5, width: 11, height: 2, fill: '#fafafa' }),   // Santa, with his white trim
        sv('path', { d: `M${sx + 30} ${sy - 6} L${sx + 26} ${sy - 7}`, stroke: '#d32f2f', 'stroke-width': 2.4, 'stroke-linecap': 'round' }),   // his arm to the reins
        // his face to the viewer (Tweakers, 21 Dec: "a pity his face stays out of view"): eyes, rosy cheeks and nose,
        // the moustache and the beard below them
        sv('circle', { cx: sx + 32, cy: sy - 15, r: 3.8, fill: '#ffe0b2' }),
        sv('circle', { cx: sx + 30.3, cy: sy - 14.4, r: 0.9, fill: '#f48fb1', opacity: 0.8 }), sv('circle', { cx: sx + 33.7, cy: sy - 14.4, r: 0.9, fill: '#f48fb1', opacity: 0.8 }),
        sv('circle', { cx: sx + 30.8, cy: sy - 15.7, r: 0.5, fill: '#3e2723' }), sv('circle', { cx: sx + 33.2, cy: sy - 15.7, r: 0.5, fill: '#3e2723' }),
        sv('ellipse', { cx: sx + 32, cy: sy - 11.2, rx: 3.6, ry: 3, fill: '#fafafa' }),
        sv('path', { d: `M${sx + 29.6} ${sy - 13.2} Q${sx + 32} ${sy - 14.8} ${sx + 34.4} ${sy - 13.2} Q${sx + 32} ${sy - 12.4} ${sx + 29.6} ${sy - 13.2} Z`, fill: '#fafafa' }),
        sv('circle', { cx: sx + 32, cy: sy - 14.3, r: 0.75, fill: '#ef9a9a' }),
        sv('path', { d: `M${sx + 28.4} ${sy - 17.5} Q${sx + 33} ${sy - 25} ${sx + 39} ${sy - 21} L${sx + 35.6} ${sy - 17.5} Z`, fill: '#d32f2f' }),
        sv('rect', { x: sx + 28, y: sy - 18.6, width: 8, height: 2, rx: 1, fill: '#fafafa' }), sv('circle', { cx: sx + 39, cy: sy - 21, r: 1.5, fill: '#fafafa' }));
      const sk = nar ? 1.4 : 1.9, big = sv('g', { transform: `translate(0 ${sy}) scale(${sk}) translate(0 ${-sy})` });   // larger than drawn above
      big.append(...santa.childNodes); santa.append(big);
      santa.style.setProperty('--x0', (G.W + 60) + 'px'); santa.style.setProperty('--x1', (U(0, 0)[0] - 80) + 'px');
      const fw = sv('g', { class: 'ef-fw' }), FWC = ['#ffd54f', '#ef5350', '#42a5f5', '#ec407a', '#66bb6a'];
      [[U(40, -26), 0], [U(170, -42), 1.3], [U(395, -18), 2.4], [U(285, -48), 3.3]].forEach(([[cx, cy], dl], k) => {
        const b = sv('g', { class: 'ef-burst' }); b.style.animationDelay = dl + 's';
        for (let i = 0; i < 12; i++) { const a = i * Math.PI / 6, c = FWC[(k + i) % FWC.length];
          b.append(sv('line', { x1: cx + 5 * Math.cos(a), y1: cy + 5 * Math.sin(a), x2: cx + 17 * Math.cos(a), y2: cy + 17 * Math.sin(a), stroke: c, 'stroke-width': 2, 'stroke-linecap': 'round' }),
            sv('circle', { cx: cx + 21 * Math.cos(a), cy: cy + 21 * Math.sin(a), r: 1.6, fill: c })); }
        fw.append(b); });
      wxBack.after(fw, santa);
      // Easter Saturday to Monday: coloured eggs in the grass in front of the house, a bunny hopping past with Animate on
      const easter = (y) => { const a = y % 19, b = Math.floor(y / 100), c = y % 100, h = (19 * a + b - Math.floor(b / 4) - Math.floor((8 * b + 13) / 25) + 15) % 30,
        l = (32 + 2 * (b % 4) + 2 * Math.floor(c / 4) - h - c % 4) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451), n = h + l - 7 * m + 114;
        return new Date(y, Math.floor(n / 31) - 1, n % 31 + 1); };   // the Gregorian computus
      const isEaster = (f) => { const t = f.kind === 'now' || isoS(f.ts) == null ? Date.now() : isoS(f.ts) * 1000, d = new Date(globalThis.HEISHAOPT_DATE || t),
        e = easter(d.getFullYear()), k = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - e) / 864e5); return k >= -1 && k <= 1; };
      const eggs = sv('g', { class: 'ef-easter' }), gy = U(0, 344)[1], EGG = [['#f48fb1', '#fff59d'], ['#81d4fa', '#ffffff'], ['#fff176', '#ef9a9a'], ['#a5d6a7', '#ce93d8'], ['#ce93d8', '#fff59d'], ['#ffcc80', '#81d4fa']];
      [[40, 0], [118, 2], [196, -1], [300, 1], [352, -1], [404, 2]].forEach(([x, dy], i) => { const [ex] = U(x, 0), [c1, c2] = EGG[i];
        eggs.append(sv('ellipse', { cx: ex, cy: gy + dy, rx: 5.5, ry: 7.5, fill: c1, transform: `rotate(${(i % 2 ? 12 : -10)} ${ex} ${gy + dy})` }),
          sv('path', { d: `M${ex - 5} ${gy + dy - 1} q2.5 -2.5 5 0 t5 0`, stroke: c2, 'stroke-width': 1.6, fill: 'none', transform: `rotate(${(i % 2 ? 12 : -10)} ${ex} ${gy + dy})` })); });
      const bun = sv('g', { class: 'ef-bunny' }), bx = 0, by = gy + 2, bunIn = sv('g', { class: 'ef-hop' });
      bunIn.append(sv('ellipse', { cx: bx, cy: by - 8, rx: 10, ry: 7, fill: '#eceff1' }), sv('circle', { cx: bx - 9, cy: by - 15, r: 5, fill: '#eceff1' }),
        sv('ellipse', { cx: bx - 10, cy: by - 26, rx: 1.8, ry: 7, fill: '#eceff1', transform: `rotate(-12 ${bx - 10} ${by - 26})` }), sv('ellipse', { cx: bx - 6, cy: by - 26, rx: 1.8, ry: 7, fill: '#eceff1', transform: `rotate(10 ${bx - 6} ${by - 26})` }),
        sv('ellipse', { cx: bx - 6, cy: by - 26, rx: .8, ry: 5, fill: '#f8bbd0', transform: `rotate(10 ${bx - 6} ${by - 26})` }),
        sv('circle', { cx: bx - 11, cy: by - 16, r: 1, fill: '#37474f' }), sv('circle', { cx: bx + 10, cy: by - 10, r: 3, fill: '#ffffff' }));
      bun.append(bunIn); bun.style.setProperty('--x0', (U(0, 0)[0] - 40) + 'px'); bun.style.setProperty('--x1', (G.W + 40) + 'px');
      lay.labels.append(eggs, bun);
      ups.push((f) => { eggs.style.display = bun.style.display = isEaster(f) ? '' : 'none'; });
      ups.push((f) => { const [m, d] = dayOf(f); tree.style.display = santa.style.display = m === 12 && d <= 26 ? '' : 'none'; fw.style.display = (m === 12 && d === 31) || (m === 1 && d === 1) ? '' : 'none'; });
      let wxKey = null;
      const WX_SNOW = '#b9cddd', WX_RAIN = PAL.plan2, WX_ICE = PAL.plan2;
      const cloudG = (x, y, s, col, op) => sv('g', { transform: `translate(${x.toFixed(1)} ${y.toFixed(1)}) scale(${s.toFixed(2)})`, opacity: op },
        sv('ellipse', { cx: 0, cy: 8, rx: 40, ry: 13, fill: col }), sv('circle', { cx: -16, cy: 1, r: 15, fill: col }),
        sv('circle', { cx: 5, cy: -6, r: 20, fill: col }), sv('circle', { cx: 24, cy: 4, r: 13, fill: col }));
      const wxOf = (f) => {
        const s = f.sky || null; if (!s) return null;
        const code = num(s.code), rain = num(s.rain) || 0, snowf = num(s.snow) || 0, cloud = num(s.cloud), vis = num(s.vis), t = num(f.t_air != null ? f.t_air : f.t_out);
        const depth = num(s.depth) != null ? num(s.depth) * 100 : null;     // cm of snow lying on the ground (Open-Meteo: m)
        const snowy = snowf > 0.05 || (code != null && ((code >= 71 && code <= 77) || code === 85 || code === 86)) || (rain > 0.05 && t != null && t <= 0.5);
        const wet = rain > 0.05 || snowf > 0.05 || (code != null && code >= 51) || (vis != null && vis < 1000) || num(f.rh) >= 85;
        return { code, rain, snowf, snowy, cloud: cloud == null ? (code >= 3 ? 100 : code === 2 ? 50 : 0) : cloud,
          fog: (vis != null && vis < 1000) || code === 45 || code === 48, storm: code != null && code >= 95,
          amount: snowy ? Math.max(snowf, rain) : rain, frost: t != null && t > -7 && t < 5 && wet, depth: depth != null && depth >= 0.5 ? depth : null };
      };
      const WX_TXT = (c) => c == null ? null : c === 0 ? T('Clear') : c === 1 ? T('Mainly clear') : c === 2 ? T('Partly cloudy') : c === 3 ? T('Overcast')
        : c === 45 || c === 48 ? T('Fog') : c === 56 || c === 57 ? T('Freezing drizzle') : c >= 51 && c <= 55 ? T('Drizzle') : c === 66 || c === 67 ? T('Freezing rain')
        : c >= 61 && c <= 65 ? T('Rain') : c >= 71 && c <= 77 ? T('Snow') : c >= 80 && c <= 82 ? T('Rain showers') : c === 85 || c === 86 ? T('Snow showers')
        : c === 95 ? T('Thunderstorm') : c >= 96 ? T('Thunderstorm with hail') : null;
      const wxDraw = (f) => {
        const w = wxOf(f), sa = sunAt(f), wind = num(f.wind) || 0;
        const key = w ? [w.code, Math.round(w.cloud / 15), Math.round(w.amount * 4), w.snowy, w.fog, w.storm, w.frost, w.depth == null ? -1 : Math.round(w.depth), (num(f.t_air != null ? f.t_air : f.t_out) ?? 9) <= 0, sa.el > 0, Math.round(wind / 10), Math.round(sa.x / 20)].join() : '';
        if (key === wxKey) return;
        wxKey = key; wxBack.replaceChildren(); wxFront.replaceChildren(); frostG.replaceChildren(); wxSun.replaceChildren();
        if (!w) return;
        let seed = 7; const rnd = () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };
        const dark = w.cloud > 85 || w.amount > 1, cCol = dark ? th.meas : th.measLight;   // one solid shape per cloud, see-through as a whole
        const drift = wind > 1 ? clamp(200 / wind, 4, 40) : 60;
        // clouds: up to 6, behind the drawing; from half cover on one in front of the sun
        const n = Math.round(clamp(w.cloud, 0, 100) / 100 * 6);
        for (let i = 0; i < n; i++) {
          const [x, y] = U(20 + (i * 71 + rnd() * 40) % 360, -34 + rnd() * 30), g = sv('g', { class: 'ef-drift' }, cloudG(x, y, 0.6 + rnd() * 0.45, cCol, dark ? 0.5 : 0.4));
          g.style.animationDuration = (drift * (0.8 + rnd() * 0.5)).toFixed(1) + 's'; g.style.animationDelay = (-rnd() * drift).toFixed(1) + 's';
          wxBack.append(g);
        }
        if (w.cloud >= 60 && sa.el > 0) { const g = sv('g', { class: 'ef-drift' }, cloudG(sa.x + 4, sa.y + 7, 0.62, cCol, 0.8));
          g.style.animationDuration = '16s'; wxSun.append(g); }
        // rain or snow, from the clouds onto the roof
        if (w.amount > 0.05) {
          const k = Math.round(clamp(6 + w.amount * (w.snowy ? 16 : 7), 6, 44)), slant = clamp(wind / 60, 0, 1.4) * 60;
          for (let i = 0; i < k; i++) {
            const ux = -10 + rnd() * 450, top = -14 + rnd() * 14, fall = roofY(clamp(ux, 6, 434)) - top - 3, at = rnd() * fall, sx = slant / 120;
            const [x, y] = U(ux - slant * 0.5 + at * sx, top + at);
            const e = w.snowy ? sv('circle', { cx: x.toFixed(1), cy: y.toFixed(1), r: (2.2 + rnd() * 1.6).toFixed(1), fill: WX_SNOW, class: 'ef-flake' })
              : sv('line', { x1: x.toFixed(1), y1: y.toFixed(1), x2: (x + slant / 10).toFixed(1), y2: (y + 9).toFixed(1), stroke: WX_RAIN, 'stroke-width': 1.8, 'stroke-linecap': 'round', class: 'ef-drop' });
            e.style.setProperty('--y0', (-at).toFixed(0) + 'px'); e.style.setProperty('--y1', (fall - at).toFixed(0) + 'px');
            e.style.setProperty('--x0', (-at * sx).toFixed(0) + 'px'); e.style.setProperty('--x1', ((fall - at) * sx).toFixed(0) + 'px');
            e.style.animationDuration = (w.snowy ? 4 + rnd() * 3 : 0.7 + rnd() * 0.4).toFixed(2) + 's'; e.style.animationDelay = (-rnd() * 5).toFixed(2) + 's';
            wxBack.append(e);
          }
        }
        // snow lying: on the roof and on the ground, thicker with the depth (Open-Meteo's snow depth); while it snows
        // without a depth known, a thin layer on the roof. Drawn as snow: a soft, uneven top over the roof line, a
        // rounded overhang at the eaves, drifts piled against the house on the ground, a blue-grey shade under it and a
        // few icicles at the eaves when it freezes
        if (w.depth != null || (w.snowy && w.amount > 0.05)) {
          const th2 = w.depth != null ? clamp(3 + w.depth * 0.6, 3, 14) : 3, sRnd = (() => { let q = 11; return () => { q = (q * 16807) % 2147483647; return (q - 1) / 2147483646; }; })();
          const shade = alpha(PAL.plan2, th.dark ? 0.55 : 0.85), snowFill = th.dark ? '#e3eaf0' : '#dde8f2';   // light mode: a blue-white that shows on the white card
          // a smooth closed shape: the base line (drawing points) and the snow's top above it, the top through midpoints
          const drift = (base, top) => { const pts = top.map((q) => q.map((v) => +v.toFixed(1)));
            let d = 'M' + base[0].join(' ') + ' L' + pts[0].join(' ');
            for (let i = 1; i < pts.length; i++) { const m = [(pts[i - 1][0] + pts[i][0]) / 2, (pts[i - 1][1] + pts[i][1]) / 2]; d += ' Q' + pts[i - 1].join(' ') + ' ' + m.map((v) => v.toFixed(1)).join(' '); }
            d += ' L' + pts[pts.length - 1].join(' ') + ' L' + base[base.length - 1].join(' ');
            for (let i = base.length - 2; i >= 0; i--) d += ' L' + base[i].join(' ');
            return sv('path', { d: d + ' Z', fill: snowFill, stroke: shade, 'stroke-width': 1.2, 'stroke-linejoin': 'round' }); };
          // the roof: points along both slopes, lifted by the thickness (thinner near the ridge, where it slides), lumpy;
          // past each eave a rounded overhang that droops
          const along = (x) => U(x, roofY(x)), top = [];
          const ov = Math.min(10, 2 + th2), [ex0, ey0] = along(6), [ex1, ey1] = along(434);
          top.push([ex0 - ov, ey0 + ov * 0.5], [ex0 - ov * 0.6, ey0 - th2 * 0.5]);
          for (let x = 14; x <= 426; x += 16) { const [px, py] = along(x), ridge = 1 - 0.45 * Math.max(0, 1 - Math.abs(x - 220) / 40);
            top.push([px, py - th2 * ridge * (0.6 + 0.7 * sRnd())]); }
          top.push([ex1 + ov * 0.6, ey1 - th2 * 0.5], [ex1 + ov, ey1 + ov * 0.5]);
          wxFront.append(drift([[ex0 - ov, ey0 + ov * 0.5], along(6), along(220), along(434), [ex1 + ov, ey1 + ov * 0.5]], top));
          // icicles under the eaves when it freezes
          const tA = num(f.t_air != null ? f.t_air : f.t_out);
          if (tA != null && tA <= 0) for (const [x0, y0, dir] of [[ex0, ey0, 1], [ex1, ey1, -1]]) for (let i = 0; i < 4; i++) {
            const x = x0 + dir * (6 + i * 9), y = y0 + 2 + i * 9 * 74 / 214, l = 4 + sRnd() * 7;
            wxFront.append(sv('path', { d: 'M' + (x - 1.6).toFixed(1) + ' ' + y.toFixed(1) + ' L' + x.toFixed(1) + ' ' + (y + l).toFixed(1) + ' L' + (x + 1.6).toFixed(1) + ' ' + y.toFixed(1) + ' Z', fill: snowFill, stroke: shade, 'stroke-width': 0.8 })); }
          // the ground: a snow cover with gentle bumps, piled up against both walls
          if (w.depth != null) {
            const gh = clamp(3 + w.depth * 0.5, 3, 15), gtop = [];
            for (let x = -12; x <= 452; x += 18) { const wall = Math.max(0, 1 - Math.min(Math.abs(x - 24), Math.abs(x - 416)) / 28);
              gtop.push(U(x, 332 - gh * (0.55 + 0.6 * sRnd() + 0.9 * wall))); }
            wxBack.append(drift([U(-12, 333), U(452, 333)], gtop));   // behind the drawing: the values stay readable
          }
        }
        // fog: three bands across the house, behind it
        if (w.fog) for (let i = 0; i < 3; i++) { const [x, y] = U(-20 + rnd() * 30, 120 + i * 70), b = sv('rect', { x, y, width: 480, height: 22, rx: 11, fill: th.meas, opacity: 0.16, class: 'ef-fog' });
          b.style.animationDuration = (9 + rnd() * 5).toFixed(1) + 's'; b.style.animationDelay = (-rnd() * 8).toFixed(1) + 's'; wxBack.append(b); }
        if (w.storm) { const [x, y] = U(120, -30); wxFront.append(sv('path', { d: 'M' + x + ' ' + y + ' l-10 26 h9 l-10 26 l22 -32 h-9 l9 -20 Z', fill: C.sun, class: 'ef-flash' })); }
        // frost on the outdoor coil: around the fan
        if (w.frost) { const fc0 = O(52, 200);
          for (const [a, r, s] of [[20, 44, 1], [80, 46, 0.8], [150, 44, 1.1], [215, 45, 0.9], [285, 44, 1], [340, 46, 0.8]]) {
            const x = fc0[0] + r * Math.cos(a * Math.PI / 180), y = fc0[1] + r * Math.sin(a * Math.PI / 180), st = sv('g', { transform: `translate(${x.toFixed(1)} ${y.toFixed(1)}) scale(${s})` });
            for (const rot of [0, 60, 120]) st.append(sv('line', { x1: -5, y1: 0, x2: 5, y2: 0, stroke: WX_ICE, 'stroke-width': 1.5, 'stroke-linecap': 'round', transform: 'rotate(' + rot + ')' }));
            frostG.append(st);
          } }
      };
      ups.push(wxDraw);
      // the weather's name, on the clouds and the frost: hover or tap
      // over the parts but under every label, so the values (sun, wind, store …) stay readable in any weather
      tipOn(wxFront, 'sky', (f) => { const w = wxOf(f); return { v: w ? (WX_TXT(w.code) || '–') + (w.amount > 0.05 ? ', ' + fxD(w.amount, 1) + (w.snowy ? ' cm/h' : ' mm/h') : '') + ', ' + T('clouds') + ' ' + Math.round(w.cloud) + ' %'
          + (w.depth != null ? ', ' + T('snow on the ground') + ' ' + fxD(w.depth, 0) + ' cm' : '') : null,
        src: f.kind === 'measured' ? T('Open-Meteo\'s weather for that hour.') : T('Open-Meteo\'s forecast.') }; });
      tipOn(frostG, 'frost', (f) => ({ v: wxOf(f) && wxOf(f).frost ? T('Near 0 °C and wet') : null }));
      const R = { x: U(150, 158)[0], y: U(0, 158)[1], w: 124, h: 66 };
      const hb = (k) => (f) => f.house ? f.house[k] : null;
      if (fitted) {
        const msrc = (f) => model(f);
        arrow([U(40, 46), U(96, 104), U(172, 158)], 'sun', C.sun, hb('sun_kw'), { model: true, pill: U(30, 112), name: 'Sun', src: msrc, reverse: false,
          // aimed at the room's centre and ending on its edge; while heat-source symbols stand above the room, at its left third
          ptsFn: (f) => { const sa = sunAt(f), glyphs = (hyb && roomSrc) || (perSrc && f.kind === 'now');
            const cx = R.x + R.w / (glyphs ? 3 : 2), cy = R.y + R.h / 2, dx = sa.x - cx, dy = sa.y - cy;
            const k = Math.min(dx ? (dx > 0 ? R.x + R.w - cx : cx - R.x) / Math.abs(dx) : Infinity, dy ? (R.h / 2) / Math.abs(dy) : Infinity), to = [cx + dx * k, cy + dy * k];
            const n = Math.hypot(dx, dy) || 1; return [[sa.x - dx / n * 22, sa.y - dy / n * 22], to]; },
          pillAt: (f, tw) => { const sa = sunAt(f); return [sa.x > U(220, 0)[0] ? sa.x - 26 - tw : sa.x + 26, sa.y - 11]; } });
        arrow([U(104, 258), U(134, 258), U(160, 224)], 'emit', C.heat, (f) => f.house ? f.house.emit_kw : null, { pill: U(104, 268), name: 'Emitters',
          src: (f) => (f.kind === 'now' ? (f.emit_from === 'radiators' ? T('The emitter law on the corrected water temperatures (HeishaOpt\'s water node): what the emitters give the rooms now. It differs from the heat pump\'s heat into the water while the water warms up or cools down (the water stores heat), and by the hot water.') : T('The house heat power now (corrected).')) : f.kind === 'plan' ? T('The planned heat into the water (the emitters give about this over the hour).') : T('The house heat power, hourly mean (corrected): the heat pump\'s heat without the hot water.')) });
        if (hyb && !roomSrc) arrow([U(104, 286), U(176, 286), U(190, 224)], 'hybrid', C.hybrid, hb('boiler_kw'), { show: (f) => !!f.house, layer: lay.bands });
        arrow([U(212, 326), U(212, 224)], 'internal', C.internal, hb('internal_kw'), { model: true, pill: U(100, 298), name: 'People', src: msrc });
        arrow([U(196, 326), U(196, 224)], 'other', C.other, hb('other_kw'), { show: (f) => f.house && f.house.other_kw > 0.05 && !(perSrc && f.kind === 'now'), src: (f) => f.kind === 'plan' ? T('The plan\'s assumption: the heat now, fading out.') : T('Observed (sensor.wpo_other_heat).') });
        arrow([U(274, 210), U(442, 210)], 'trans', C.trans, hb('trans_kw'), { model: true, pill: nar ? U(290, 160) : U(454, 199), name: 'Walls', src: msrc });
        arrow([U(262, 158), U(330, 118), U(446, 98)], 'wind', C.wind, hb('wind_kw'), { model: true, pill: nar ? U(318, 62) : U(454, 87), name: 'Wind', src: msrc });
        // the house as a heat store: empty at the lowest room temperature, full at 1 K above the target; the target marked on it
        const gx = U(380, 236), gw = 30, gh = 88, gy = (lv) => gx[1] + gh * (1 - clamp(lv, 0, 1));
        const gFill = sv('rect', { x: gx[0] - 3, width: gw + 6, height: 3, rx: 1, class: 'ef-mark' });   // the fill level: a line, as the room's
        const gBand = sv('rect', { x: gx[0], width: gw, class: 'ef-aim', style: 'fill:' + C.comfort });   // the band the plan aims for
        const gAt = sv('line', { x1: gx[0] - 4, x2: gx[0] + gw + 4, class: 'ef-zl', style: 'stroke:' + C.comfort });
        const gZ = sv('text', { x: gx[0] + gw + 8, class: 'ef-sub', text: '0' });   // beside the target's line
        const gH = sv('text', { x: gx[0] - 6, y: gx[1] + 12, class: 'ef-lab', 'text-anchor': 'end', text: L('Stored heat') });
        const gT = sv('text', { x: gx[0] - 6, y: gx[1] + 28, class: 'ef-sub', 'text-anchor': 'end' });
        const gauge = sv('g', { class: 'ef-part ef-gauge' }, sv('rect', { x: gx[0], y: gx[1], width: gw, height: gh, rx: 4, class: 'model' }), gBand, gAt, gFill, gZ, gH, gT);
        const kd = (v) => (Math.abs(v) < 9.95 ? 1 : 0);
        P.append(tipOn(gauge, 'store', (f) => { const st = f.store, hc = f.house || {};
          return { v: hc.stored_kwh != null ? vsTarget(hc.stored_kwh, kd(hc.stored_kwh)) + ' ' + L('vs target') : null,
            src: (st ? storeOut(st) + T('The house as a heat store, from the lowest room temperature to 1 °C above the target; 0 kWh, the green line, is the house at the target') + '. '
              : T('The heat in the house compared with the house at the comfort target throughout. '))
              + T('The room air and furnishings (') + fxD((this.data() || {}).mass_kwh_k, 1) + T(' kWh/K) and the walls and floors, each at its own temperature. ') + model(f) + (st ? f.free ? ' ' + freeText() : aimText(aimAt(p, num(f.target))) : '') }; }));
        const span = () => { let m = 2; for (const x of [...this.frames(), this.cur || {}]) if (x.house && x.house.stored_kwh != null) m = Math.max(m, Math.abs(x.house.stored_kwh)); return m; };
        ups.push((f) => { const st = f.store, s = f.house && f.house.stored_kwh != null ? f.house.stored_kwh : null; gauge.style.display = f.house ? '' : 'none';
          const lv = st && st.cap > 0 ? st.kwh / st.cap : s == null ? 0.5 : 0.5 + s / (2 * span());
          gFill.setAttribute('y', (gy(lv) - 1.5).toFixed(1));
          const at = st && st.cap > 0 && st.at != null ? gy(st.at / st.cap).toFixed(1) : null;
          gAt.style.display = gZ.style.display = at == null ? 'none' : ''; if (at != null) { gZ.setAttribute('y', +at + 4); gAt.setAttribute('y1', at); gAt.setAttribute('y2', at); }
          const aim = at == null || f.tmin == null || !(f.tmax > f.tmin) ? null : aimAt(p, num(f.target), f.free), wd = aim ? aim.k / (f.tmax - f.tmin) : 0;   // its half width on the bar
          gBand.style.display = aim ? '' : 'none';
          if (aim) { const top = gy(st.at / st.cap + wd); gBand.setAttribute('y', top.toFixed(1)); gBand.setAttribute('height', (gy(st.at / st.cap - wd) - top).toFixed(1)); }
          gT.textContent = s == null ? '' : vsTarget(s, kd(s)) + ' ' + L('vs target');
 });
        arrow([U(246, 224), U(246, 300), U(378, 300)], 'store', C.store, hb('stored_kw'), { model: true, pill: U(258, 308), name: 'Store',
          src: (f) => { const hb2 = f.house || {}; return T('Heat in − heat out (it closes: in = out + stored). ') + (hb2.stored_air_kw != null ? T('Room air and furnishings ') + EF_SIGNED(hb2.stored_air_kw) + T(' (the room\'s change × the fitted heat capacity), the rest ') + EF_SIGNED(hb2.stored_mass_kw) + T(' into the walls and floors') + (f.kind === 'measured' ? T(' (with what the model does not explain)') : '') + '. ' : '') + model(f); } });
      } else {
        arrow([U(104, 258), U(134, 258), U(160, 224)], 'emit', C.heat, (f) => f.house_kw, { pill: U(104, 268), name: 'Emitters', src: (f) => f.kind === 'plan' ? T('Planned heat.') : T('The house heat power (corrected).') });
      }
      // why there are no house flows: no fit yet, or their values are not in yet after a restart
      const why = sv('text', { x: U(220, 120)[0], y: U(0, 120)[1], class: 'ef-sub ef-why', 'text-anchor': 'middle' });
      lay.labels.append(why);
      ups.push((f) => { why.textContent = this.data() && !fitted ? T('Sun, losses and storage: after the first fit')
        : f.kind === 'now' && p.flowLoading() ? T('Waiting for the first values after the restart…') : ''; });
      // the room: its temperature and the target
      // 14 February (Valentine's day, by the date of the hour shown): the room is a heart
      const hx = R.x + R.w / 2, hy0 = R.y - 15, HW = 186, HH = 108, hp = (fx, fy) => (hx + fx * HW).toFixed(1) + ' ' + (hy0 + fy * HH).toFixed(1);
      const heart = sv('path', { d: 'M' + hp(0, .17) + ' C' + hp(-.08, -.04) + ' ' + hp(-.5, -.04) + ' ' + hp(-.5, .3) + ' C' + hp(-.5, .56) + ' ' + hp(-.16, .76) + ' ' + hp(0, 1)
        + ' C' + hp(.16, .76) + ' ' + hp(.5, .56) + ' ' + hp(.5, .3) + ' C' + hp(.5, -.04) + ' ' + hp(.08, -.04) + ' ' + hp(0, .17) + ' Z', class: 'ef-box ef-heart' });
      const roomRect = sv('rect', { x: R.x, y: R.y, width: R.w, height: R.h, rx: 8, class: 'ef-box' });
      ups.push((f) => { const [m, d] = dayOf(f), v = m === 2 && d === 14; heart.style.display = v ? '' : 'none'; roomRect.style.display = v ? 'none' : ''; });
      const rg = sv('g', { class: 'ef-b ef-room' }, heart, roomRect,
        sv('text', { x: R.x + R.w / 2, y: R.y + 15, class: 'ef-lab', 'text-anchor': 'middle', text: 'Room' }));
      const rv = sv('text', { x: R.x + R.w / 2, y: R.y + 37, class: 'ef-val big', 'text-anchor': 'middle' });
      const bandBg = sv('rect', { x: R.x + 12, y: R.y + 48, width: R.w - 24, height: 6, rx: 3, class: 'ef-track' });
      // from the lowest room temperature (left) to 1 K above the target: the target green, the room a line
      const goal = sv('rect', { y: R.y + 45, width: 3, height: 12, rx: 1, style: 'fill:' + C.comfort }), mark = sv('rect', { y: R.y + 45, width: 3, height: 12, rx: 1, class: 'ef-mark' });
      const aimed = sv('rect', { y: R.y + 48, height: 6, class: 'ef-aim', style: 'fill:' + C.comfort });   // the band the plan aims for
      rg.append(rv, bandBg, aimed, goal, mark); lay.labels.append(tipOn(rg, 'room', (f) => ({ v: fmtUD(f.room, '°C'),
        src: (f.target != null ? T('Target ') + fxD(f.target, 2) + ' °C' + (f.tmin != null ? T(', lowest ') + fxD(f.tmin, 2) + ' °C' : '') + '.' + (f.free ? ' ' + freeText() : aimText(aimAt(p, num(f.target)))) + ' ' : '') + (f.kind === 'plan' ? T('The plan\'s room.') : f.kind === 'measured' ? T('The room sensor, hourly mean.') : T('The room sensor now.')) })));
      ups.push((f) => { rv.textContent = fmtUD(f.room, '°C'); const t = num(f.target), a = f.tmin != null ? f.tmin : (t != null ? t : 20) - 1, b = f.tmax != null ? f.tmax : (t != null ? t : 20) + 1;
        const X = (v) => R.x + 12 + (R.w - 24) * clamp((v - a) / (b - a), 0, 1);
        for (const [z, v] of [[goal, t], [mark, f.room]]) { z.style.display = v != null ? '' : 'none'; if (v != null) z.setAttribute('x', (X(v) - 1.5).toFixed(1)); }
        const aim = aimAt(p, t, f.free); aimed.style.display = aim ? '' : 'none';
        if (aim) { aimed.setAttribute('x', X(aim.lo).toFixed(1)); aimed.setAttribute('width', (X(aim.hi) - X(aim.lo)).toFixed(1)); } });
      // a "planned" stamp on the drawing
      const stamp = sv('text', { x: G.W - 8, y: 18, class: 'ef-stamp', 'text-anchor': 'end' });
      lay.labels.append(stamp);
      ups.push((f) => { stamp.textContent = (f.kind === 'plan' ? T('PLAN') : f.kind === 'measured' ? T('MEASURED · HOURLY MEAN') : ''); stamp.setAttribute('fill', f.kind === 'plan' ? PAL.plan : th.text); });
      this.$svg.replaceChildren(svg);
    }
  }
  // "Why this plan": three columns (now and why, the house as a heat store, the next change) and one footer line
  // (the cheapest heating, the most expensive hour, the second heat source), all read from the plan's own rows and
  // the Energy flows' live values; nothing new is computed on the server
  function whyText(p) {
    const all = p.attr('plan_heat').plan || [], dt = rowDt(all), n = nowS();
    const rows = all.filter((r) => isoS(r.start) + dt > n);
    if (rows.length < 4) return md('*No plan yet: the reasons show once there is a plan.*');
    const eur = (v) => money(v) + '/kWh', day0 = tf(n, 'ymd');
    const at = (r) => tf(isoS(r.start), tf(isoS(r.start), 'ymd') === day0 ? 'hm' : 'dhm'), till = (r) => tf(isoS(r.start) + dt, 'hm');
    const dur = (sec) => { const m = Math.round(sec / 900) * 15; return m < 60 ? m + ' min' : Math.floor(m / 60) + ' h' + (m % 60 ? ' ' + (m % 60) + ' min' : ''); };
    const heat = (r) => (num(r.q) || 0) > 0.05, srcOn = (r) => (num(r.q_boiler) || 0) > 0.05;
    const state = (r) => r.tank ? 'tank' : srcOn(r) && !heat(r) ? 'src' : heat(r) ? 'heat' : 'off';
    const avg = (a, f) => a.length ? a.reduce((x, r) => x + (num(f(r)) || 0), 0) / a.length : null;
    const src = T(SRC.name), srcL = I18N.lang === 'de' ? src : src.toLowerCase();
    const r0 = rows[0], ahead = rows.slice(1, Math.round(12 * 3600 / dt) + 1);
    const pAvg = avg(rows.slice(0, Math.round(24 * 3600 / dt)), (r) => r.price);
    const col = (dot, head, big, sub) => '<div class="why-col"><div class="why-k">' + (dot ? '<span class="why-dot" style="background:' + dot + '"></span>' : '') + esc(head) + '</div><div class="why-big">' + big + '</div><div class="why-s">' + sub + '</div></div>';
    // the room now against the target
    let lv = null; try { lv = p.energyFlow ? p.energyFlow.live() : null; } catch (e) { lv = null; }
    const st = lv && lv.store, room = lv ? num(lv.room) : null, goal = num(r0.target), off = room != null && goal != null ? room - goal : null, below = off != null && off < -0.25, free = r0.target != null && r0.band_low === null;   // free: outside the comfort hours
    // now, and why
    let nb, ns;
    if (r0.tank) { nb = T('Hot water'); ns = md(pAvg != null && r0.price < pAvg * 0.9 ? T('A Tank run, below the average price of the coming day (') + eur(pAvg) + ').' : T('A Tank run.')); }
    else if (state(r0) === 'src') { nb = esc(src); ns = md(T('Cheaper than the heat pump at ') + fx(r0.t_out, 0) + T(' °C outside.')); }
    else if (!heat(r0)) { nb = T('Off'); ns = md(pAvg != null && r0.price >= pAvg * 1.15 ? T('Price peak: the house runs on its stored heat.') : T('The house runs on its stored heat.')); }
    else {
      const dear = ahead.reduce((m, r) => (m == null || r.price > m.price ? r : m), null), warm = num(r0.t_room) != null && num(r0.target) != null && r0.t_room > r0.target + 0.15;
      nb = (r0.mode === 'low' ? T('Minimum load') : T('Heating')) + ' ' + fx(r0.q, 1) + ' kW';
      ns = md(dear && dear.price > r0.price * 1.25 && (warm || !heat(dear) || (num(dear.q) || 0) < (num(r0.q) || 0) - 0.2)
        ? T('Dearer hours follow (') + eur(dear.price) + T(' at ') + at(dear) + T('): the house stores heat now.')
        : r0.mode === 'low' ? T('The lowest compressor frequency holds the room.')
          : free ? T('Outside the comfort hours: heating at the best moment before they start.') : below ? T('The room is below its target of @1 °C: warming it up.').split('@1').join(fxD(goal, 2))
            : T('Keeping the room around its target of @1 °C at @2 °C outside.').split('@1').join(fxD(goal, 2)).split('@2').join(fx(r0.t_out, 0)));
    }
    const cNow = col('#EF9F27', T('Now') + ' · ' + tf(n, 'hm'), esc(nb) + ' · ' + esc(eur(r0.price)), ns);
    // the house as a heat store (the Energy flows' live values)
    const margin = off != null ? md(T('Room ') + fx(room, 1) + ' °C, ' + (Math.abs(off) < 0.05 ? T('on its target.') : fx(Math.abs(off), 1) + (off < 0 ? T(' °C below its target.') : T(' °C above its target.')))) : '';
    // the heat to or above the target in words: a minus sign looked like a fault
    const kwhOff = (v) => fx(Math.abs(v), 0) + ' kWh', goalText = (v) => md(Math.round(v) === 0 ? T('At the comfort target. ') : v < 0 ? T('of heat needed to reach the comfort target. ') : T('more heat than at the comfort target. '));
    let cHouse;
    if (st && st.cap > 0) {
      // as the Energy flows' gauge: green the target, the content a line
      const pc = (v) => (clamp(v / st.cap, 0, 1) * 100).toFixed(1) + '%';
      const aim = aimAt(p, goal, free), wide = aim && lv.tmax > lv.tmin ? st.cap * aim.k / (lv.tmax - lv.tmin) : 0;   // the band the plan aims for, kWh each way
      cHouse = col(null, T('House as heat store'), kwhOff(st.kwh - st.at), goalText(st.kwh - st.at) +
        '<div class="why-bar">' + (wide ? '<s style="left:' + pc(st.at - wide) + ';right:calc(100% - ' + pc(st.at + wide) + ')"></s>' : '') + (st.at != null ? '<u style="left:calc(' + pc(st.at) + ' - 0.75px)"></u>' : '')
          + '<i style="left:calc(' + pc(st.kwh) + ' - 1.5px)"></i></div>' + md(storeOut(st)) + margin);
    } else if (lv && lv.house && lv.house.stored_kwh != null) {
      const sk = lv.house.stored_kwh;
      cHouse = col(null, T('House as heat store'), kwhOff(sk), goalText(sk) + margin);
    } else cHouse = col(null, T('House as heat store'), '–', md(T('Shown once the House model is fitted.')));
    // the next change in the plan
    const s0 = state(r0), k1 = rows.findIndex((r) => state(r) !== s0);
    let cNext;
    if (k1 < 0) cNext = col('#378ADD', T('Next'), esc(T('No change')), md(T('The plan keeps this up to its end.')));
    else {
      const r1 = rows[k1], s1 = state(r1), k2 = rows.findIndex((r, k) => k > k1 && state(r) !== s1), run = rows.slice(k1, k2 < 0 ? rows.length : k2);
      const what = { heat: T('Heating'), off: T('Off'), tank: T('Hot water'), src: src }[s1];
      let sub = s1 === 'heat' ? fx(avg(run, (r) => r.q), 1) + T(' kW for ') + dur(run.length * dt) + T(' at ') + eur(avg(run, (r) => r.price)) + T(' on average.')
        : s1 === 'off' ? dur(run.length * dt) + T(' off: the house runs on its stored heat.')
          : s1 === 'tank' ? T('A Tank run of ') + dur(run.length * dt) + T(' at ') + eur(r1.price) + '.'
            : T('For ') + dur(run.length * dt) + T(': cheaper than the heat pump at ') + fx(r1.t_out, 0) + T(' °C outside.');
      const tk = s1 === 'tank' || r0.tank ? null : rows.slice(k1 + 1).find((r) => r.tank);
      if (tk) sub += '\n' + T('Hot water run: ') + at(tk) + '.';
      cNext = col('#378ADD', T('Next') + ' · ' + T('in ') + dur(isoS(r1.start) - n), esc(at(r1) + ' · ' + what), md(sub));
    }
    // the footer: the cheapest heating (the heated quarters within 10 % of the cheapest heated price, the longest
    // unbroken stretch of them), the most expensive hour and the second heat source
    const foot = [], hp = rows.slice(1).filter(heat), pMin = hp.length ? Math.min(...hp.map((r) => r.price)) : null, blocks = [];
    for (const r of rows.slice(1)) { const b = blocks[blocks.length - 1], ok = heat(r) && r.price <= pMin + Math.max(0.005, Math.abs(pMin) * 0.1); if (ok) { if (b && b.open) b.rows.push(r); else blocks.push({ rows: [r], open: true }); } else if (b) b.open = false; }
    const cheap = blocks.filter((b) => b.rows.length >= 2).map((b) => ({ ...b, p: avg(b.rows, (r) => r.price) })).sort((a, b) => b.rows.length - a.rows.length || a.p - b.p)[0];
    if (cheap && pAvg != null && cheap.p < pAvg * 0.95)
      foot.push(T('**Cheapest heating:** ') + at(cheap.rows[0]) + '–' + till(cheap.rows[cheap.rows.length - 1]) + ', ' + fx(cheap.rows.reduce((x, r) => x + (num(r.q) || 0) * dt / 3600, 0), 0) + T(' kWh at ') + eur(cheap.p));
    const top = rows.slice(1).reduce((m, r) => (m == null || r.price > m.price ? r : m), null);
    if (top && pAvg != null && top.price > pAvg * 1.15) {
      const qAvg = avg(rows.filter(heat), (r) => r.q);
      foot.push(T('**Most expensive:** ') + at(top) + ', ' + eur(top.price) + (!heat(top) ? T(', off there') : qAvg != null && top.q < qAvg - 0.2 ? T(', ') + fx(top.q, 1) + T(' kW there against ') + fx(qAvg, 1) + T(' kW on average') : ''));
    }
    const sr = s0 === 'src' || (k1 >= 0 && state(rows[k1]) === 'src') ? null : rows.slice(1).find(srcOn);
    if (sr) foot.push(T('**The {src} takes over:** ').split('{src}').join(srcL) + at(sr));
    return '<div class="why-g">' + cNow + cHouse + cNext + '</div>' + (foot.length ? '<div class="why-foot">' + foot.map(md).join(' &nbsp;·&nbsp; ') + '</div>' : '');
  }
  function energyCard(p) {
    const ef = new EnergyFlow(p); p.energyFlow = ef;
    const card = h('div', { class: 'card ef-card' }, h('h2', {}, 'Energy flows', p.tip(() => md(T('The heat pump takes energy from the **outdoor air** and adds **electricity**: together the **heat** into the heating water (arrow widths in kW, one scale). The water loop carries it to the **emitters**; the house also gains **sun** and the heat of **people and appliances**, loses heat **through the walls** (by the temperature difference) and **by wind**, and **stores** the rest in its air, walls and floors (or draws on that store). ')
      + T('Measured values are HeishaOpt\'s corrected ones (with a heat meter: its values); the house\'s flows are estimates from the fitted House model. **Now** shows the live values; ◀ ▶ or the strip go through the last 24 hours (hourly means) and the plan. Hover or tap any part for its value and where it comes from.')), 'About the energy flows')), ef.el);
    p.blocks.push({ update: () => ef.update() });
    return card;
  }

  customElements.define(TAG, HeishaOptPanel);
  window.HeishaOptPanel = { SERIES, QUANT, CHARTS, resample, bucketFor, tf, isoS, tzOffset, axisVals, timeVals, hour12, priceNowText, EnergyFlow };   // for the smoke test
})();
