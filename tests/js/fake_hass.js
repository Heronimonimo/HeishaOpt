/* A synthetic Home Assistant `hass` object for the HeishaOpt panel: states shaped like the integration's entities,
 * history, long-term statistics, the panel_data websocket command and services. Synthetic data only (a made-up
 * house and heat pump), used by the panel preview (tests/js/build_preview.mjs) and the CI smoke test. */
(function (root) {
  'use strict';
  const H = 3600, D = 86400, TAU = 2 * Math.PI;
  const frac = (x) => x - Math.floor(x);
  const hod = (t) => frac((t + H) / D) * 24;                     // hour of day, UTC+1
  // the made-up weather and heat pump, as functions of time (s)
  const out = (t) => 4 + 4 * Math.sin(TAU * (hod(t) - 9) / 24) + 3 * Math.sin(TAU * t / (5.3 * D)) + 3 * Math.sin(TAU * t / (37 * D));
  const duty = (t) => Math.min(0.95, Math.max(0.15, (16 - out(t)) / 17));
  const dhw = (t) => hod(t) >= 14 && hod(t) < 14.75;
  const running = (t) => dhw(t) || frac(t / (2.6 * H)) < duty(t);
  const hz = (t) => !running(t) ? 0 : Math.round(dhw(t) ? 42 : 19 + 34 * Math.max(0, duty(t) - 0.25) + 2 * Math.sin(t / 700));
  const cop = (t) => Math.max(1.6, 4.6 + 0.09 * out(t) - 0.035 * (hz(t) - 20) - (dhw(t) ? 1.4 : 0));
  const heat = (t) => running(t) ? 0.115 * hz(t) + 0.6 : 0;
  const elec = (t) => running(t) ? heat(t) / cop(t) : 0.012;
  const defrost = (t) => running(t) && out(t) < 5 && frac(t / (1.4 * H)) < 0.05;
  const outlet = (t) => running(t) ? (dhw(t) ? 48 : 24 + 0.22 * hz(t) + 0.25 * (12 - out(t))) - (defrost(t) ? 6 : 0) : 23.5;
  const inlet = (t) => outlet(t) - (running(t) ? 3.4 : 0.4);
  const room = (t) => 21.1 + 0.25 * Math.sin(TAU * (hod(t) - 15) / 24) + 0.08 * Math.sin(t / 5000);
  const irr = (t) => Math.max(0, 380 * Math.sin(Math.PI * (hod(t) - 8.3) / 8.4)) * (0.6 + 0.4 * Math.sin(t / 90000));
  const wind = (t) => 16 + 9 * Math.sin(t / 61000) + 3 * Math.sin(t / 7000);
  const rh = (t) => 86 + 8 * Math.sin(t / 50000 + 1);
  const rawPrice = (t) => { const h = Math.floor(hod(t)); return +(0.06 + 0.07 * Math.max(0, Math.sin(TAU * (h - 4) / 24)) + 0.09 * (h >= 17 && h < 21) - 0.05 * (h >= 11 && h < 15) + 0.02 * Math.sin(Math.floor(t / D))).toFixed(4); };
  const allIn = (v) => (v + 0.02 + 0.1016) * 1.21;
  const pump = (t) => running(t) ? 12.5 + 3 * duty(t) : 0;
  const AIR = { offset: 0.39, sun: 0.15, wind: -0.58, wind_ref: 15 };          // the local air shift (model.local_air)
  const air = (t) => out(t) + AIR.offset + AIR.sun * irr(t) / 100 + AIR.wind * (wind(t) - AIR.wind_ref) / 10;
  const altOn = (t) => out(t) < 2;
  const ALT = { offset_k: -6, slope: -0.16 };                                  // the alternative sensor's reading: T + a + b·T
  const altRd = (t) => t + ALT.offset_k + ALT.slope * t;
  const stepHz = (r) => { r = Math.round(r); return r <= -11 ? 69 : r <= -4 ? 59 : r <= 4 ? 47 : 35; };   // the 5 kW's steps by the reading                                             // the alternative sensor on when cold
  const roomEst = (t) => 21.1 + 0.25 * Math.sin(TAU * (hod(t) - 15) / 24);     // the filter: the room without the noise
  const FN = {
    'sensor.hp_compressor_freq': hz, 'sensor.hp_s0_watt': (t) => elec(t) * 1000, 'sensor.wpo_heat_power': heat,
    'sensor.wpo_house_heat_power': (t) => dhw(t) ? 0 : heat(t), 'sensor.wpo_hot_water_heat_power': (t) => dhw(t) ? heat(t) : 0,
    'sensor.hp_main_outlet_temp': outlet, 'sensor.hp_main_inlet_temp': inlet, 'sensor.hp_main_target_temp': (t) => running(t) ? Math.round(outlet(t) + 1) : 20,
    'sensor.wpo_corrected_flow_temperature': (t) => outlet(t) - 2.3, 'sensor.wpo_corrected_return_temperature': (t) => inlet(t) - 2.3,
    'sensor.wpo_corrected_flow_rate': (t) => running(t) ? pump(t) - 0.72 : 0, 'sensor.wpo_outdoor_air': air, 'sensor.hp_outside_temp': (t) => air(t) - (altOn(t) ? 5.5 : 0),
    'sensor.living_room_temperature': room, 'sensor.knmi_temperature': out, 'sensor.knmi_irradiance': irr, 'sensor.knmi_wind_speed': wind, 'sensor.knmi_humidity': rh,
    'sensor.nordpool_kwh': rawPrice, 'sensor.hp_pump_flow': pump, 'sensor.wpo_cop_now': (t) => running(t) && !dhw(t) ? +cop(t).toFixed(2) : null,
    'sensor.wpo_freq_wanted': (t) => running(t) ? hz(t) + Math.round(Math.sin(t / 900) * 2) : null, 'sensor.wpo_freq_estimate': (t) => running(t) ? hz(t) + 0.6 * Math.sin(t / 400) : 0,
    'sensor.wpo_water_target': (t) => running(t) ? Math.round(outlet(t) + 1) : 20, 'sensor.wpo_power_limit_hz': () => null,
    'number.wpo_power_limit': () => 0, 'number.wpo_power_limit_plan': () => 0, 'sensor.wpo_radiator_heat': (t) => 0.9 * heat(t) + 0.2,
    'sensor.wpo_fit_rmse': (t) => 0.12 + 0.03 * Math.sin(t / (3 * D)), 'sensor.wpo_model_bias': (t) => 0.15 * Math.sin(t / 40000),
    'sensor.wpo_plan_cost': (t) => 3.6 + 1.2 * Math.max(0, (10 - out(t)) / 10), 'sensor.wpo_plan_saving': (t) => 0.25 + 0.1 * Math.sin(t / D),
    'sensor.hp_three_way_valve': (t) => dhw(t) ? 'Tank' : 'Room', 'switch.hp_defrost': (t) => defrost(t) ? 'on' : 'off',
  };
  const UNITS = { 'sensor.hp_compressor_freq': 'Hz', 'sensor.hp_s0_watt': 'W', 'sensor.nordpool_kwh': 'EUR/kWh', 'sensor.knmi_wind_speed': 'km/h', 'sensor.knmi_irradiance': 'W/m²',
    'sensor.knmi_humidity': '%', 'sensor.hp_pump_flow': 'L/min', 'sensor.wpo_corrected_flow_rate': 'L/min', 'sensor.wpo_outdoor_air': '°C', 'number.wpo_power_limit': 'W', 'number.wpo_power_limit_plan': 'W', 'sensor.wpo_fit_rmse': 'K', 'sensor.wpo_model_bias': 'K', 'sensor.wpo_plan_cost': '€', 'sensor.wpo_plan_saving': '€' };
  for (const k of Object.keys(FN)) if (!UNITS[k]) UNITS[k] = /temp|temperature|target/.test(k) ? '°C' : /power|heat/.test(k) ? 'kW' : '';

  function plan(now) {
    const t0 = Math.floor(now / 900) * 900, rows = [];
    let tr = room(t0), wtr = 26;
    for (let i = 0; i < 192; i++) {
      const t = t0 + i * 900, h = hod(t), night = h >= 22 || h < 6, tmin = night ? 20.5 : 21.0, o = out(t) - 0.5;
      const cheap = rawPrice(t) < 0.11, need = (16 - o) / 17;
      const mode = (cheap && need > 0.25) ? 'normal' : (need > 0.45 || frac(t / (3 * H)) < need) ? 'low' : 'off';
      const q = mode === 'off' ? 0 : mode === 'low' ? 2.6 + 0.04 * o : 2.6 + 4 * need;
      const hzp = mode === 'off' ? 0 : mode === 'low' ? 19 : Math.round(19 + 40 * need);
      const c = q > 0 ? Math.max(1.8, 4.9 + 0.09 * o - 0.035 * (hzp - 20)) : null;
      tr += (q - 0.233 * (tr - o) + 1.1 + 0.017 * irr(t)) * 0.25 / 19.3;
      wtr = q > 0 ? 24 + 0.2 * hzp + 0.25 * (12 - o) : Math.max(tr + 1, wtr - 1.2);
      const pr = allIn(rawPrice(t));
      rows.push({ start: new Date(t * 1000).toISOString(), t_room: +tr.toFixed(2), tmin, target: tmin + 0.25, tmax: tmin + 0.75, hmin: tmin - 0.5, hmax: tmin + 1.25,
        q: +(q * 0.92).toFixed(2), q_set: +q.toFixed(2), flow: q > 0 ? +wtr.toFixed(1) : null, water: +(q > 0 ? wtr - 1.7 : wtr).toFixed(1), mode, cop: c && +c.toFixed(2),
        start_ramp: false, p_el: +(q > 0 ? q / c : 0.007).toFixed(3), price: +pr.toFixed(4), price_est: i > 80, cost: +((q > 0 ? q / c : 0.007) * pr * 0.25).toFixed(4),
        t_out: +o.toFixed(1), irr: Math.round(irr(t)), wind: +wind(t).toFixed(1), hz: hzp, rh: Math.round(rh(t)), q_max: +(5 + 0.08 * o).toFixed(2), q_max_off: 4.9,
        q_limit: null, hz_limit: null, q_max_cond: +(5 + 0.08 * o).toFixed(2), hz_max: Math.max(stepHz(o + AIR.offset), stepHz(altRd(o))), hz_max_off: stepHz(o + AIR.offset), p_el_max: +((5 + 0.08 * o) / 3.4).toFixed(3), p_el_limit: null,
        water_target: q > 0 ? Math.round(wtr + 1) : 20, pump_lpm: q > 0 ? 13 : 0, ret: q > 0 ? +(wtr - 3.4).toFixed(1) : null });
    }
    return rows;
  }

  function states(now, opts = {}) {
    const S = {}, iso = (t) => new Date(t * 1000).toISOString();
    const set = (id, state, attributes = {}) => { S[id] = { entity_id: id, state: state == null ? 'unknown' : String(state), attributes, last_changed: iso(now), last_updated: iso(now) }; };
    for (const [id, f] of Object.entries(FN)) { const v = f(now); set(id, typeof v === 'number' ? +v.toFixed(3) : v, { unit_of_measurement: UNITS[id] || undefined, state_class: 'measurement' }); }
    for (const k of ['flow_temperature', 'return_temperature']) S['sensor.wpo_corrected_' + k].attributes.water_offset_k = 2.3;
    Object.assign(S['sensor.wpo_outdoor_air'].attributes, { base: 'station', base_c: +out(now).toFixed(2), offset_k: +(air(now) - out(now)).toFixed(2) });
    const pl = plan(now);
    const hb = { target: 21.25, wind_kmh: [15, 30], sun_wm2: 80, flow_ref: 35, radiators_kw: 11.95, flow_max: 45, capacity: 'learned', short_below: -0.2, short_below_alt: -3.5,
      short_below_range: [-4.2, 4.8], short_below_alt_range: [-10.6, 1.9], climate_years: 30, points: [], max_room: [], climate: [] };
    for (let t = -20; t <= 20; t++) {
      const typ = Math.max(0, 0.233 * (21.25 - t) - 1.1 + 0.003 * 15 * (21.25 - t)), windy = typ * 1.13 + 0.25, calm = Math.max(0, typ - 0.9);
      const most = t < -11 ? 4.1 + 0.08 * (t + 15) : t < -4 ? 5.2 + 0.05 * t : t < 4 ? 4.9 + 0.06 * t : 4.3 + 0.03 * t;
      hb.points.push([t, +typ.toFixed(2), +windy.toFixed(2), +most.toFixed(2), +(most + 0.9).toFixed(2), +calm.toFixed(2)]);
      const mr = (k) => +Math.min(30, 21.25 + (most + 0.9 - k) / 0.27).toFixed(1);
      hb.max_room.push([t, mr(typ), mr(windy), mr(calm)]);
      hb.climate.push([t, +(14 * Math.exp(-((t - 6) ** 2) / 40)).toFixed(2), 0]);
    }
    const val = []; for (let i = 168; i > 0; i--) { const t = Math.floor(now / H) * H - i * H, m = room(t); val.push({ start: iso(t), measured: +m.toFixed(2), model: +(m + 0.12 * Math.sin(t / 30000) + 0.004 * (i % 24)).toFixed(2) }); }
    const fittedAt = iso(now - 5 * H);
    set('sensor.wpo_plan_heat', pl[0].q_set, { unit_of_measurement: 'kW', message: 'ok', generated_at: iso(now - 300), expected_heat_now_kw: pl[0].q, plan: pl, water_offset_k: 2.3, horizon_end: pl[pl.length - 1].start });
    set('sensor.wpo_plan_flow', pl[0].flow, { unit_of_measurement: '°C' });
    set('sensor.wpo_plan_status', 'ok, 48 h, 18.25 h on forecast');
    set('sensor.wpo_fit_status', 'ok', { message: 'ok; heat measured with House heat power (231 h)', fitted_at: fittedAt, hours_house: 958, house_rmse_24h: 0.124, validation: val, heat_balance: hb,
      start_profile: [0, 5, 10, 15, 20, 30].map((m, i) => ({ minute: m, heat: [0.72, 1.05, 0.93, 0.93, 0.94, 0.96][i], elec: 1 })) });
    set('sensor.wpo_comfort_target', 21.0, { unit_of_measurement: '°C', min: 21, max: 21.5, hard_min: 20.5, hard_max: 22, target: 21.25, room_reading: +room(now).toFixed(3), room_estimate: +roomEst(now).toFixed(3) });
    set('sensor.wpo_water_target', FN['sensor.wpo_water_target'](now), { unit_of_measurement: '°C', reason: 'planned heat 3.1 kW at minimum load', outlet: +outlet(now).toFixed(1),
      compressor_freq: hz(now), control_by: 'frequency', freq_estimate: hz(now), freq_estimate_sd: 0.8, freq_wanted: hz(now), freq_cap: null, decision: running(now) ? 'fhold' : 'off',
      check_clock: { known: true, next_check: '18:31:12', seconds_to_check: 23, steps_seen: 41 }, power_limit: {},
      recent_moves: [0, 1, 2, 3, 4, 5].map((k) => { const t = now - (k + 1) * 3100; const d = new Date((t + H) * 1000); return { start: d.toISOString().slice(11, 19), dir: k % 2 ? 'up' : 'down', from_hz: 27 - (k % 2) * 6, to_hz: 21 + (k % 2) * 6, wanted_hz: 21 + (k % 2) * 6, seconds: 120 }; }) });
    set('sensor.wpo_steering', 'shadow', { log: [0, 1, 2].map((k) => ({ ts: iso(now - k * 1800), item: k === 1 ? 'alt' : 'target', action: k === 1 ? 'on' : 'set', value: 28 - k, dry_run: true })), paused_until: {} });
    set('sensor.wpo_health', 'ok', { reduced: [] });
    set('sensor.wpo_plan_cost', 4.13, { unit_of_measurement: '€', baseline_cost: 4.21, saving: 0.08, heat_kwh: 58.9, electricity_kwh: 11.1, electricity_cost: 4.13, gas_cost: 0, gas_m3: 0 });
    set('sensor.wpo_plan_saving', 0.08, { unit_of_measurement: '€' }); set('sensor.wpo_saving_k_day', 0.35, { unit_of_measurement: '€/K·d' });
    set('sensor.wpo_water_loop_model', 0.205, { unit_of_measurement: 'kWh/K', water_mass: 0.205, emitter_u: 0.225, emitter_u_house: 0.2667, emitter_n: 1.3, emitter_n_house: 1.2, fitted_at: iso(now - 5.1 * H),
      status: 'water 0.205 kWh/K, emitters U 0.225 at n 1.3, error 0.33 K over 154 h of heating', water_calibration: { offset_k: 2.35, note: 'water readings +2.5 K against the exchanger sensor', applied: true },
      circuit_now: { lpm_per_krpm: 7.9, shift: 0.01, changed: false }, inside_envelope: true });
    set('sensor.wpo_model', 'MDC05J3E5', { name: 'WH-MDC05J3E5 (Monobloc J, 5 kW)', support: { model: 'MDC05J3E5', series: 'J', supported: true, oem_validated: false, user_validated: true, map_version: '2026.12.11-2', help_url: 'https://github.com/Heronimonimo/HeishaOpt/blob/main/docs/supported-models.md' }, frequency_steps: [{ reading_up_to: -11, max_hz: 69 }, { reading_up_to: -4, max_hz: 59 }, { reading_up_to: 4, max_hz: 47 }, { reading_up_to: null, max_hz: 35 }],
      alt_reading: { available: true, in_use: true, offset_k: ALT.offset_k, slope: ALT.slope, reading_offset_off: AIR.offset, state: 'off' },
      frequency_limits: [-20, -15, -10, -7, -2, 2, 7, 12, 15, 20].map((t) => ({ outdoor_c: t, max_hz: t < -11 ? 69 : t < -4 ? 59 : t < 4 ? 47 : 35, min_hz: 16 + (t < 0 ? 2 : 0), min_stable_hz: 19 + (t < 0 ? 2 : 0), origin: t === 2 || t === 7 ? 'learned' : t > 12 ? 'interpolated' : 'model' })) });
    set('sensor.wpo_heat_curve', '36 °C at -10 °C, 24 °C from 16 °C', { curve: { outside_low: -10, target_low: 36, outside_high: 16, target_high: 24 }, flow_lpm: 13, room: 21.25, coldest_outdoor: -10 });
    for (const [k, v] of Object.entries({ outside_low: -12, target_low: 40, outside_high: 15, target_high: 28 })) set('number.hp_z1_heat_curve_' + k + '_temp', v, { unit_of_measurement: '°C', min: -20, max: 60, step: 1 });
    set('sensor.wpo_activity', 'idle', { fit: { state: 'done', finished: fittedAt, duration_s: 41, result: 'ok' }, pump_calibration: {} });
    Object.assign(S['sensor.wpo_corrected_flow_rate'].attributes, { flow_sensor: { zero_offset_lpm: 0.72 } });
    set('sensor.wpo_unit_map', 'in use', { status: 'fitted model J (round VWS), in use', now: running(now) ? { power_kw: 0.81, hz: 31, heat_kw: 3.4, power_measured_kw: 0.84, hz_measured: 32 } : null, last_day: { minutes: 620, power_model_kwh: 9.8, power_measured_kwh: 10.1, bias_pct: -3 } });
    set('sensor.wpo_alt_sensor', 'off', { reason: 'not needed: the plan stays under the limit without it',
      defrost_guard: { status: 'ok', reason: 'the defrost guard matches', checked_at: iso(now - 3 * 3600), failed_checks: 0, heishamon: 'http://192.0.2.10', rules_version: 'heishaopt_r1_0123abcd', rules_found: 'heishaopt_r1_0123abcd', refused: null, boost_switched_off: null } });
    set('sensor.wpo_sources', 37, {}); set('sensor.wpo_second_heat_source', 'off', {});
    set('sensor.wpo_heat_pump_error', opts.hpError ? 'H62' : 'ok', opts.hpError ? { code: 'H62', meaning: 'Water flow switch abnormality', reported: 'H62', first_seen: iso(now - 2 * H), last_seen: iso(now - 60), source: 'Panasonic service manual PAPAMY2003034CE, 19.4 Error Codes Table, p.164-165' } : { reported: 'no error', history: [] });
    for (const [k, v, mn, mx, st, u] of [['target_temp', 21.25, 15, 25, 0.25, '°C'], ['soft_band', 0.25, 0, 2, 0.05, 'K'], ['hard_band', 0.75, 0, 3, 0.05, 'K'], ['night_reduction', 0.5, 0, 5, 0.1, 'K'],
      ['night_transition_min', 120, 0, 480, 15, 'min'], ['power_limit', 0, 0, 10000, 50, 'W'], ['power_limit_plan', 0, 0, 10000, 50, 'W'], ['hybrid_gas_price', 1.4, 0, 5, 0.01, '€'],
      ['markup', 0.02, 0, 1, 0.001, '€/kWh'], ['energy_tax', 0.1016, 0, 1, 0.0001, '€/kWh'], ['vat', 21, 0, 50, 1, '%'], ['flow_min', 20, 15, 40, 1, '°C'], ['flow_max', 45, 25, 60, 1, '°C'],
      ['target_low', 20, 15, 40, 1, '°C'], ['fallback_target', 35, 20, 60, 1, '°C'], ['min_on', 15, 0, 120, 5, 'min'], ['min_off', 15, 0, 120, 5, 'min'], ['pump_min_flow', 10, 5, 30, 0.5, 'L/min'],
      ['pump_dt_k', 3.2, 1, 10, 0.1, 'K'], ['heater_kw', 0, 0, 9, 1, 'kW'], ['alt_offset_k', -6, -15, 5, 0.1, 'K'], ['alt_slope', -0.16, -1, 1, 0.01, 'K/K'], ['fit_days', 40, 7, 120, 1, 'd'],
      ['hybrid_boiler_min_kw', 4, 0, 50, 0.5, 'kW'], ['hybrid_boiler_max_kw', 20, 0, 50, 0.5, 'kW'], ['hybrid_min_on', 0, 0, 240, 5, 'min'], ['hybrid_min_off', 0, 0, 240, 5, 'min'],
      ['hybrid_gas_kwh_m3', 9.77, 1, 15, 0.01, 'kWh'], ['hybrid_boiler_eff', 90, 50, 110, 1, '%'], ['hybrid_cop_7', 1, 1, 6, 0.1, ''], ['hybrid_cop_m7', 1, 1, 6, 0.1, ''], ['hybrid_boiler_flow_max', 60, 30, 80, 1, '°C'],
      ['p_heat_loss', 0.233, 0, 1, 0.001, 'kW/K'], ['p_heat_loss_wind', 0.003, 0, 1, 0.0001, ''], ['p_thermal_mass', 19.3, 0, 100, 0.1, 'kWh/K'], ['p_internal_heat_gain', 1.1, -5, 5, 0.01, 'kW'],
      ['p_sun_heat_gain', 0.017, 0, 1, 0.001, ''], ['p_mass_coupling', 4.4, 0, 20, 0.01, ''], ['p_water_mass', 0.21, 0, 2, 0.01, ''], ['p_off_drop', 0.19, 0, 2, 0.01, 'K'],
      ['p_emitter_u', 0.267, 0, 5, 0.001, ''], ['p_emitter_n', 1.2, 1, 2, 0.05, ''], ['p_air_offset', 0.39, -5, 5, 0.01, 'K'], ['p_air_sun', 0.15, -5, 5, 0.01, 'K'], ['p_air_wind', -0.58, -5, 5, 0.01, 'K']])
      if (NUM_ENTITIES.includes(k)) set('number.wpo_' + k, v, { min: mn, max: mx, step: st, mode: 'box', unit_of_measurement: u || undefined });
      else if (k.startsWith('p_')) LEARNED[k.slice(2)] = v; else WS_SETTINGS[k] = v;
    for (const [k, v] of [['price_incl', 'off'], ['price_forecast', 'on'], ['fit_auto_apply', 'on'], ['control_target', 'on'], ['control_curve', 'on'], ['control_hp_off', 'on'], ['control_pump', 'on'],
      ['control_heater', 'off'], ['use_alt', 'on'], ['control_alt', 'on'], ['correct_water_temps', 'on'], ['hybrid', opts.hybridSource ? 'on' : 'off'], ['hybrid_parallel', 'off'], ['hybrid_available', 'on'], ['hybrid_modulating', 'on']]) { if (SW_ENTITIES.includes(k)) set('switch.wpo_' + k, v); else WS_SETTINGS[k] = v === 'on'; }
    // step 8: the Model and the hybrid source are setup settings (Reconfigure), no entities
    set('select.wpo_mode', 'shadow', { options: ['off', 'shadow', 'on'] }); WS_SETTINGS.hp_model = 'auto'; WS_SETTINGS.hybrid_source = opts.hybridSource || 'gas_boiler';
    set('time.wpo_day_start', '07:00:00'); set('time.wpo_night_start', '22:00:00');
    for (const k of ['fit_now', 'apply_fit', 'replan_now', 'calibrate_pump']) set('button.wpo_' + k, iso(now - D));
    return S;
  }
  // step 8 (docs/settings-placement.md): only the daily-use settings are entities; the setup and Configure settings
  // come with panel_data (settings), the learned values too (learned)
  const NUM_ENTITIES = ['target_temp', 'soft_band', 'hard_band', 'night_reduction', 'night_transition_min', 'power_limit', 'power_limit_plan', 'hybrid_gas_price'];
  const SW_ENTITIES = ['control_target', 'control_curve', 'control_hp_off', 'control_pump', 'control_heater', 'hybrid_available'];
  const WS_SETTINGS = {}, LEARNED = {};
  // the Settings tab's editors (ha/panel_settings.py): a few metas of each place and the entry's own choices
  const SETTING_META = { markup: { dom: 'number', place: 'setup', min: 0, max: 1, step: 0.0001, unit: '€/kWh' }, tariff: { dom: 'select', place: 'setup', options: ['dynamic', 'fixed', 'two_rate'] },
    hp_model: { dom: 'select', place: 'setup', options: ['auto', 'MDC05J3E5'] }, hybrid_source: { dom: 'select', place: 'setup', options: ['gas_boiler', 'electric_element', 'pellet_stove', 'airco'] },
    flow_max: { dom: 'number', place: 'options', min: 25, max: 65, step: 0.5, unit: '°C' }, use_alt: { dom: 'switch', place: 'options' },
    p_heat_loss: { dom: 'number', place: 'learned', min: 0.01, max: 2, step: 0.001, unit: 'kW/K' }, hide_panel: { dom: 'switch', place: 'panel' } };
  const OPTIONS_VIEW = { sources: { room: 'sensor.living_room_temperature' }, device: null, schedules: [{ entity_id: 'schedule.cooking', kw: 2 }], heat_sources: [],
    hide_panel: false, schedules_key: 'power_schedules', heat_sources_key: 'heat_sources', device_label: 'HeishaMon device',
    source_info: [{ key: 'room', label: 'Room temperature', domains: ['sensor'], required: true }, { key: 'price', label: 'Electricity price', domains: ['sensor'], required: true }] };
  const SOURCES = { room: 'sensor.living_room_temperature', outdoor: 'sensor.knmi_temperature', irradiance: 'sensor.knmi_irradiance', wind: 'sensor.knmi_wind_speed', humidity: 'sensor.knmi_humidity',
    price: 'sensor.nordpool_kwh', heat_power: 'sensor.wpo_heat_power', elec_power: 'sensor.hp_s0_watt', outlet: 'sensor.hp_main_outlet_temp', inlet: 'sensor.hp_main_inlet_temp',
    pump_flow: 'sensor.hp_pump_flow', compressor_freq: 'sensor.hp_compressor_freq', three_way_valve: 'sensor.hp_three_way_valve', defrost: 'switch.hp_defrost',
    outdoor_hp: 'sensor.hp_outside_temp' };

  // the measured saving per day (history/saving.py) for the last 60 days: a few days not compared
  function savingDays(now) {
    const days = [];
    for (let k = 60; k >= 1; k--) {
      const t = now - k * D, date = new Date(t * 1000 + H * 1000).toISOString().slice(0, 10), o = out(t);
      if (k % 17 === 5) { days.push({ date, status: 'missing', reason: k % 2 ? 'only 64 % of the day measured' : 'no price for 13:00' }); continue; }
      const base = 3.2 + 0.35 * Math.max(0, 12 - o), sv = +(base * (0.09 + 0.03 * Math.sin(t / 200000))).toFixed(3);
      days.push({ date, status: 'ok', saving: sv, saving_kwh: +(sv / 0.3).toFixed(2), baseline_cost: +base.toFixed(3), measured_cost: +(base - sv).toFixed(3), factor: 1.02 });
    }
    return { version: 1, updated_at: new Date(now * 1000).toISOString(), message: '1 day(s) computed, 1 compared', days };
  }
  function sample(eid, t) { const f = FN[eid]; if (!f) return null; const v = f(t); return typeof v === 'number' ? +v.toFixed(3) : v; }
  function makeFakeHass(opts = {}) {
    const now = () => Date.now() / 1000;
    const hass = {
      states: states(now(), opts), config: { time_zone: 'Europe/Amsterdam', unit_system: { temperature: '°C' } }, themes: { darkMode: !!opts.dark }, user: { is_admin: true }, language: 'en',
      calls: [], wsSettings: WS_SETTINGS,
      async callWS(msg) {
        if (msg.type === 'wp_optimizer/panel_data') {
          const ents = {}; for (const id of Object.keys(hass.states)) { const m = id.match(/^\w+\.wpo_(.+)$/); if (m) ents[m[1]] = id; }
          return { version: 'preview', entry_id: 'preview', sources: SOURCES, entities: ents, attributes: {}, settings: Object.assign({ mode: 'shadow' }, WS_SETTINGS), learned: LEARNED, setting_meta: SETTING_META, options: OPTIONS_VIEW, defrost_guard: { status: 'ok', marker: 'heishaopt_r1_0123abcd', rules: 'on heishaopt_r1_0123abcd then\n   #hoRules = 1;\nend\n\non deice then\n   (preview)\nend\n' }, tariff: opts.tariff || { kind: 'dynamic', text: 'dynamic tariff' }, model_report: { url: 'https://github.com/Heronimonimo/HeishaOpt/issues/new?template=model_report.yml&labels=model-report', report: { model: 'MDC05J3E5' } }, air: AIR, notices: opts.notices || [], saving: savingDays(now()) };
        }
        if (/^wp_optimizer\/set_(setting|source|list)$/.test(msg.type)) {   // the Settings tab's editors
          hass.calls.push(['ws', msg.type, msg]);
          if (msg.type === 'wp_optimizer/set_setting') WS_SETTINGS[msg.key] = msg.value;
          return { ok: true };
        }
        if (msg.type === 'history/history_during_period') {
          const a = Date.parse(msg.start_time) / 1000, b = Math.min(Date.parse(msg.end_time) / 1000, now()), r = {}, step = b - a > 3 * D ? 300 : 60;
          for (const id of msg.entity_ids) {
            if (id === 'sensor.wpo_comfort_target' && !msg.no_attributes) { const rows = []; for (let t = a; t < b; t += 900) { const n = hod(t) >= 22 || hod(t) < 6, mn = n ? 20.5 : 21; rows.push({ s: String(mn), a: { min: mn, max: mn + 0.5, hard_min: mn - 0.5, hard_max: mn + 1, room_estimate: +roomEst(t).toFixed(3) }, lu: t }); } r[id] = rows; continue; }
            if (!FN[id]) continue;
            const rows = []; let last;
            for (let t = Math.floor(a / step) * step; t < b; t += step) { const v = sample(id, Math.max(t, a)); if (v !== last) { rows.push({ s: v == null ? 'unknown' : String(v), lu: Math.max(t, a) }); last = v; } }
            r[id] = rows;
          }
          return r;
        }
        if (msg.type === 'recorder/statistics_during_period') {
          const a = Date.parse(msg.start_time) / 1000, b = Math.min(Date.parse(msg.end_time) / 1000, now()), r = {}, per = msg.period === '5minute' ? 300 : H;
          for (const id of msg.statistic_ids) {
            if (!FN[id] || id.startsWith('number.') || typeof FN[id](a) === 'string') continue;
            const rows = [];
            for (let t = Math.ceil(a / per) * per; t + per <= b; t += per) {
              const vs = []; for (let k = 0; k < 12; k++) { const v = FN[id](t + k * per / 12); if (v != null) vs.push(v); }
              if (vs.length) rows.push({ start: t * 1000, end: (t + per) * 1000, mean: vs.reduce((s, v) => s + v, 0) / vs.length, max: Math.max(...vs), min: Math.min(...vs) });
            }
            r[id] = rows;
          }
          return r;
        }
        throw new Error('unknown command ' + msg.type);
      },
      async callService(domain, service, data) {
        hass.calls.push([domain, service, data]);
        const s = hass.states[data.entity_id]; if (!s) return;
        const v = service === 'set_value' ? (data.value != null ? data.value : data.time) : service === 'select_option' ? data.option : service === 'turn_on' ? 'on' : service === 'turn_off' ? 'off' : s.state;
        hass.states = Object.assign({}, hass.states, { [data.entity_id]: Object.assign({}, s, { state: String(v) }) });
        if (opts.onChange) opts.onChange(hass);
      },
    };
    return hass;
  }
  root.makeFakeHass = makeFakeHass;
})(typeof window !== 'undefined' ? window : globalThis);
