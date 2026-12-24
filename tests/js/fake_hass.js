/* A synthetic Home Assistant `hass` object for the HeishaOpt panel: states shaped like the integration's entities,
 * history, long-term statistics, the panel_data websocket command and services. Synthetic data only (a made-up
 * house and a 9 kW split heat pump on a Dutch winter day, from one small seeded model), used by the panel preview (tests/js/build_preview.mjs) and the CI smoke test. */
(function (root) {
  'use strict';
  const H = 3600, D = 86400, TAU = 2 * Math.PI;
  const frac = (x) => x - Math.floor(x);
  const hod = (t) => frac((t + H) / D) * 24;                     // hour of day, UTC+1
  // A tiny deterministic model of a Dutch winter, a 0.23 kW/K house and a 9 kW split heat pump (J generation): the
  // weather and the price are functions of time; one simulation (5-minute steps, 400 days back to 3 days ahead) plans
  // on/off and the output by price every 15 minutes, as HeishaOpt does, and steps the room (1R1C). History is that
  // simulation (the room with a little sensor noise); the plan is its continuation from now, so both meet at now.
  const NOW0 = Date.now() / 1000;
  const doy = (t) => (((t + H) / D - 4) % 365.25 + 365.25) % 365.25;
  const hsh = (i) => frac(Math.sin(i * 12.9898 + 78.233) * 43758.5453);       // seeded noise in [0, 1)
  const smooth = (t, per, seed) => { const x = t / per, i = Math.floor(x); let f = x - i; f = f * f * (3 - 2 * f); return hsh(i + seed) * (1 - f) + hsh(i + 1 + seed) * f; };
  const cloud = (t) => 0.25 + 0.75 * smooth(t, D, 11);
  const seas = (t) => 10.5 - 7 * Math.cos(TAU * (doy(t) - 20) / 365.25);
  const irrClear = (t) => { const dl = 12 + 4.3 * Math.cos(TAU * (doy(t) - 172) / 365.25), x = (hod(t) - (12.7 - dl / 2)) / dl;
    return x <= 0 || x >= 1 ? 0 : (520 + 330 * Math.cos(TAU * (doy(t) - 172) / 365.25)) * Math.pow(Math.sin(Math.PI * x), 1.5); };
  const irr = (t) => irrClear(t) * (1 - 0.8 * cloud(t));
  const dshape = (h) => h >= 7.5 && h <= 14.5 ? -Math.cos(Math.PI * (h - 7.5) / 7) : Math.cos(Math.PI * (((h - 14.5) % 24 + 24) % 24) / 17);   // -1 at 07:30, +1 at 14:30
  const out = (t) => seas(t) + 6.4 * (smooth(t, 3.1 * D, 51) - 0.5) + 3.6 * (smooth(t, 8.7 * D, 53) - 0.5) + 2 * (smooth(t, 1.3 * D, 5) - 0.5)
    - 11 * Math.exp(-Math.pow((t - (NOW0 - 12 * D)) / (2.4 * D), 2)) + 2.4 * (1 - 0.55 * cloud(t)) * dshape(hod(t));   // a frosty spell 12 days ago
  const wind = (t) => Math.max(2, 14 + 18 * (smooth(t, 2.2 * D, 41) - 0.5) + 6 * (smooth(t, 0.4 * D, 3) - 0.5) + 2 * (smooth(t, 0.08 * D, 43) - 0.5) + 2 * Math.max(0, dshape(hod(t))));
  const rh = (t) => Math.min(99, 84 - 7 * dshape(hod(t)) + 8 * (cloud(t) - 0.5) - 0.12 * (seas(t) - 4));
  // the day-ahead price (excl. tax): cheap at night and around midday, peaks around 8 and 18 h; windy days cheaper
  const PRICE_H = [0.086, 0.081, 0.078, 0.076, 0.077, 0.083, 0.099, 0.128, 0.142, 0.126, 0.108, 0.096, 0.088, 0.086, 0.094, 0.110, 0.136, 0.168, 0.172, 0.151, 0.126, 0.111, 0.101, 0.093];
  const rawPrice = (t) => { const hs = Math.floor((t + H) / H) * H - H, h = Math.floor(hod(hs));
    return +(PRICE_H[h] * (0.85 + 0.3 * hsh(Math.floor((hs + H) / D) + 7)) - 0.004 * (wind(hs) - 14) - 0.00011 * irrClear(hs + 1800) * (1 - cloud(hs))).toFixed(4); };
  const allIn = (v) => (v + 0.02 + 0.0916) * 1.21;
  const AIR = { offset: 0.39, sun: 0.15, wind: -0.58, wind_ref: 15 };          // the local air shift (model.local_air)
  const air = (t) => out(t) + AIR.offset + AIR.sun * irr(t) / 100 + AIR.wind * (wind(t) - AIR.wind_ref) / 10;
  const ALT = { offset_k: -6, slope: -0.16 };                                  // the alternative sensor: the reading = T + a + b·T
  const readingOn = (a) => a + ALT.offset_k + ALT.slope * (a - AIR.offset) - AIR.offset;
  const stepHz = (r) => r <= -11 ? 95 : 72.5;                                  // the 9 kW J's maximum by its outdoor reading
  // the house (the learned values shown) and the heat pump
  const HL = 0.233, HLW = 0.0015, CAP = 19.3, GAIN = 0.45, GSUN = 0.006, EU = 0.27, EN = 1.25, LPM = 15, OFFS = 2.3;
  const TARGET = 21.25, SOFT = 0.25, HARD = 0.75, NRED = 0.5, DAY0 = 7, NIGHT0 = 22, TRANS = 2;
  const lowerDrop = (t) => { const h = hod(t); if (h >= DAY0 - TRANS && h < DAY0) return NRED * (DAY0 - h) / TRANS; if (h >= NIGHT0 && h < NIGHT0 + TRANS) return NRED * (h - NIGHT0) / TRANS; return h >= DAY0 && h < NIGHT0 ? 0 : NRED; };
  const bounds = (t) => { const d = lowerDrop(t); return { lo: TARGET - SOFT - d, hi: TARGET + SOFT, hlo: TARGET - HARD - d, hhi: TARGET + HARD }; };
  const ua = (t) => HL + HLW * wind(t);
  const qmin = (a) => 2.3 + 0.03 * a, q72 = (a) => 7.9 + 0.1 * a;
  const qAt = (hz, a) => qmin(a) + (hz - 19) * (q72(a) - qmin(a)) / 53.5;
  const hzFor = (q, a) => 19 + (q - qmin(a)) * 53.5 / (q72(a) - qmin(a));
  const copOf = (flow, a, hz) => Math.max(2, Math.min(5.6, 0.47 * (flow + 273.15) / (flow - a + 6) * (1 - 0.004 * Math.max(0, hz - 35)) * (hz < 22 ? 0.93 : 1)));
  const waterFor = (q, tr) => tr + Math.pow(Math.max(q, 0) / EU, 1 / EN);
  const isDhw = (t) => { const h = hod(t); return h >= 13.5 && h < 14.17; };
  const DT = 300, T0 = Math.floor(NOW0 / D) * D - 400 * D, N = Math.ceil((NOW0 + 3 * D - T0) / DT);
  const SIM = { tr: new Float64Array(N), mode: new Uint8Array(N), qh: new Float64Array(N), qw: new Float64Array(N), hz: new Float64Array(N), flow: new Float64Array(N),
    ret: new Float64Array(N), lpm: new Float64Array(N), cop: new Float64Array(N), el: new Float64Array(N), defrost: new Uint8Array(N), alt: new Uint8Array(N), bias: new Float64Array(N) };   // mode: 0 off, 1 low, 2 normal, 3 hot water
  (function simulate() {
    let tr = 21.0, tw = 25, mode = 0, q = 0, runSlots = 0, altOn = false, bias = 0;
    for (let i = 0; i < N; i++) {
      const t = T0 + i * DT, a = air(t), o = out(t), b = bounds(t), dhw = isDhw(t);
      if (i % 3 === 0 && !dhw) {                   // the plan's 15-minute decision: aim high in the band when cheap
        const p = allIn(rawPrice(t)); let below = 0; for (let k = -8; k < 16; k++) if (allIn(rawPrice(t + k * H)) < p) below++;
        const aim = b.lo + 0.08 + (b.hi - b.lo - 0.16) * (1 - below / 24);
        const need = ua(t) * (tr - o) - GAIN - GSUN * irr(t) + CAP * (aim - tr) / 2;
        altOn = a < -4;
        const qmx = qAt(stepHz(altOn ? readingOn(a) : a), a);
        if (tr > b.hi - 0.05 || need <= 0.35 * qmin(a)) { mode = 0; q = 0; } else if (need < 1.05 * qmin(a)) { mode = 1; q = qmin(a); } else { mode = 2; q = Math.min(need, qmx); }
      }
      const run = dhw || mode > 0; runSlots = run ? runSlots + 1 : 0;
      const defrost = run && !dhw && a < 4 && rh(t) > 78 && runSlots % 18 === 17;
      let qh = 0, qw = 0, hz = 0, flow, ret, lpm = 0, c = 0;
      if (dhw) { qw = 5.5; hz = 50; flow = 49.5; ret = 42.8; lpm = 18; c = 2.7 * (1 + 0.02 * a); }
      else if (mode > 0) {
        hz = mode === 2 ? Math.round(hzFor(q, a)) : 19; qh = q; lpm = mode === 2 ? LPM : 12;
        tw += (waterFor(qh, tr) - tw) * (1 - Math.exp(-DT / 600));
        let dT = qh / (lpm / 60 * 4.18);
        if (defrost) { qh = -1.2; hz = 60; tw -= 3; dT = -1.4; }
        flow = tw + dT / 2; ret = tw - dT / 2; c = copOf(flow, a, hz);
      } else { tw = tr + (tw - tr) * Math.exp(-DT / 2400); flow = ret = tw; }
      const el = !run ? 0.012 : defrost ? 1.05 : (qw + Math.max(qh, 0)) / c + 0.035;
      tr += ((mode > 0 && !dhw ? qh : 0) - ua(t) * (tr - o) + GAIN + GSUN * irr(t)) * DT / H / CAP;
      SIM.tr[i] = tr; SIM.mode[i] = dhw ? 3 : mode; SIM.qh[i] = dhw ? 0 : qh; SIM.qw[i] = qw; SIM.hz[i] = hz; SIM.flow[i] = flow; SIM.ret[i] = ret;
      bias += ((0.35 * (Math.max(0, wind(t) - 18) / 10 + 0.8 * Math.exp(-Math.pow((t - (NOW0 - 12 * D)) / (2 * D), 2))) - irr(t) / 1500 + 0.12 * (smooth(t, 1.5 * D, 75) - 0.5)) - bias) * DT / (8 * H); SIM.bias[i] = bias;
      SIM.lpm[i] = lpm; SIM.cop[i] = run && !defrost ? c : 0; SIM.el[i] = el; SIM.defrost[i] = defrost ? 1 : 0; SIM.alt[i] = altOn ? 1 : 0;
    }
  })();
  const ix = (t) => Math.max(0, Math.min(N - 1, Math.floor((t - T0) / DT)));
  const lin = (arr, t) => { const x = Math.max(0, Math.min(N - 1.001, (t - T0) / DT)), i = Math.floor(x), f = x - i; return arr[i] * (1 - f) + arr[i + 1] * f; };
  const at = (k) => (t) => SIM[k][ix(t)];
  const running = (t) => SIM.mode[ix(t)] > 0, dhw = (t) => SIM.mode[ix(t)] === 3, defrost = (t) => SIM.defrost[ix(t)] === 1;
  const roomSim = (t) => lin(SIM.tr, t);
  const room = (t) => roomSim(t) + 0.04 * (smooth(t, 1800, 61) - 0.5) + 0.02 * (smooth(t, 420, 63) - 0.5);   // the sensor: a little seeded noise
  const hz = at('hz'), elec = at('el'), flowC = (t) => lin(SIM.flow, t), retC = (t) => lin(SIM.ret, t), lpm = at('lpm');
  const heat = (t) => SIM.qh[ix(t)] + SIM.qw[ix(t)];
  const outlet = (t) => flowC(t) + OFFS, inlet = (t) => retC(t) + OFFS;
  const cop = (t) => { const c = SIM.cop[ix(t)]; return c > 0 ? c : null; };
  const altOn = (t) => SIM.alt[ix(t)] === 1;
  const rdg = (t) => altOn(t) ? readingOn(air(t)) : air(t);
  const roomEst = roomSim;                                                     // the filter: the room without the noise
  // what the House model misses: wind above the usual, sun (the gains it learns least well), the frost spell (a
  // regime outside its fit window), plus seeded day-to-day noise; the nightly fit (03:00) reports the 24 h error
  const miss = (t) => 0.5 * Math.max(0, wind(t) - 18) / 10 + irr(t) / 400 + 0.8 * Math.exp(-Math.pow((t - (NOW0 - 12 * D)) / (2 * D), 2));
  const fitRmse = (t) => { const d = Math.floor((t + H - 3 * H) / D), te = d * D + 2 * H; let m = 0; for (let k = 0; k < 24; k++) m += miss(te - k * H) / 24;
    return 0.075 + 0.06 * m + 0.025 * hsh(d + 71); };
  // the plan's cost over the next 24 h and the share it saves (history: the same simulation)
  const CUM = new Float64Array(N + 1); for (let i = 0; i < N; i++) CUM[i + 1] = CUM[i] + (SIM.mode[i] === 3 ? 0.012 : SIM.el[i]) * allIn(rawPrice(T0 + i * DT)) * DT / H;   // space heating (hot water left out, as the plan)
  const planCost = (t) => { const i = ix(t), j = Math.min(N, i + Math.round(D / DT)); return CUM[j] - CUM[i]; };
  const dayCost = (d0) => CUM[Math.min(N, ix(d0 + D))] - CUM[ix(d0)];
  const saveFrac = (t) => 0.05 + 0.07 * smooth(t, 2 * D, 73);
  const FN = {
    'sensor.hp_compressor_freq': hz, 'sensor.hp_s0_watt': (t) => elec(t) * 1000, 'sensor.wpo_heat_power': heat,
    'sensor.wpo_house_heat_power': (t) => SIM.qh[ix(t)], 'sensor.wpo_hot_water_heat_power': (t) => SIM.qw[ix(t)],
    'sensor.hp_main_outlet_temp': outlet, 'sensor.hp_main_inlet_temp': inlet, 'sensor.hp_main_target_temp': (t) => running(t) ? Math.round(outlet(t) + 1) : 20,
    'sensor.wpo_corrected_flow_temperature': flowC, 'sensor.wpo_corrected_return_temperature': retC,
    'sensor.wpo_corrected_flow_rate': lpm, 'sensor.wpo_outdoor_air': air, 'sensor.hp_outside_temp': rdg,
    'sensor.living_room_temperature': room,
    'sensor.nordpool_kwh': rawPrice, 'sensor.hp_pump_flow': (t) => lpm(t) > 0 ? lpm(t) + 0.72 : 0, 'sensor.wpo_cop_now': (t) => running(t) && !dhw(t) && cop(t) ? +cop(t).toFixed(2) : null,
    'sensor.wpo_freq_wanted': (t) => running(t) ? hz(t) + Math.round(3 * (smooth(t, 900, 65) - 0.5)) : null, 'sensor.wpo_freq_estimate': (t) => running(t) ? hz(t) + 1.2 * (smooth(t, 400, 67) - 0.5) : 0,
    'sensor.wpo_water_target': (t) => running(t) ? Math.round(outlet(t) + 1) : 20, 'sensor.wpo_power_limit_hz': () => null,
    'number.wpo_power_limit': () => 0, 'number.wpo_power_limit_plan': () => 0,
    'sensor.wpo_radiator_heat': (t) => dhw(t) ? 0 : EU * Math.pow(Math.max(0, (flowC(t) + retC(t)) / 2 - roomSim(t)), EN),
    'sensor.wpo_fit_rmse': (t) => +fitRmse(t).toFixed(3), 'sensor.wpo_model_bias': (t) => +lin(SIM.bias, t).toFixed(3),
    'sensor.wpo_plan_cost': (t) => +planCost(t).toFixed(2), 'sensor.wpo_plan_saving': (t) => +(planCost(t) * saveFrac(t)).toFixed(2),
    'sensor.hp_three_way_valve': (t) => dhw(t) ? 'Tank' : 'Room', 'switch.hp_defrost': (t) => defrost(t) ? 'on' : 'off',
    'sensor.hp_fan1_motor_speed': (t) => running(t) ? Math.round(280 + 7 * hz(t)) : 0, 'sensor.hp_discharge_temp': (t) => running(t) ? +(flowC(t) + 12 + 0.35 * hz(t)).toFixed(1) : +(air(t) + 2).toFixed(1),
    'binary_sensor.hp_dhw_installed': () => 'on', 'binary_sensor.hp_heater_on': () => 'off', 'sensor.hp_inside_pipe_temp': (t) => running(t) ? +(retC(t) + 2.5).toFixed(1) : +retC(t).toFixed(1),
    'sensor.hp_high_pressure': (t) => running(t) ? +(10 + 0.38 * flowC(t)).toFixed(1) : 12.0, 'sensor.hp_main_hex_outlet_temp': (t) => +flowC(t).toFixed(1), 'sensor.hp_outside_pipe_temp': (t) => running(t) ? +(air(t) - 6 - 0.08 * hz(t)).toFixed(1) : +air(t).toFixed(1),
    'sensor.hp_expansion_valve': (t) => running(t) ? Math.min(120, Math.round(35 + 1.2 * hz(t))) : 0,
    'sensor.hp_eva_outlet_temp': (t) => running(t) ? +(air(t) - 3 - 0.06 * hz(t)).toFixed(1) : +air(t).toFixed(1),
  };
  const UNITS = { 'sensor.hp_fan1_motor_speed': 'R/min', 'sensor.hp_compressor_freq': 'Hz', 'sensor.hp_s0_watt': 'W', 'sensor.nordpool_kwh': 'EUR/kWh',
    'sensor.hp_pump_flow': 'L/min', 'sensor.hp_high_pressure': 'Kgf/cm2', 'sensor.wpo_corrected_flow_rate': 'L/min', 'sensor.wpo_outdoor_air': '°C', 'number.wpo_power_limit': 'W', 'number.wpo_power_limit_plan': 'W', 'sensor.wpo_fit_rmse': 'K', 'sensor.wpo_model_bias': 'K', 'sensor.wpo_plan_cost': '€', 'sensor.wpo_plan_saving': '€' };
  for (const k of Object.keys(FN)) if (!UNITS[k]) UNITS[k] = /temp|temperature|target/.test(k) ? '°C' : /power|heat/.test(k) ? 'kW' : '';

  // the plan: the simulation from now on in 15-minute steps (water on the heat pump's raw scale, + the sensors' offset),
  // its room continuing from the measured room now
  function plan(now) {
    const t0 = Math.floor(now / 900) * 900, rows = [], dev = room(now) - roomSim(now);
    const mid = Math.floor((now + H) / D) * D - H + D, known = hod(now) < 13 ? mid : mid + D;      // day-ahead prices until then
    for (let i = 0; i < 192; i++) {
      const t = t0 + i * 900, te = t + 900, a = air(t + 450), o = out(t + 450), b = bounds(te);
      let on = 0, q = 0, e = 0, hzs = 0, fl = 0, rt = 0, cs = 0, nc = 0, lp = 0;
      for (let j = 0; j < 3; j++) { const s = ix(t + j * DT), m = SIM.mode[s];
        if (m === 1 || m === 2) { on++; q += SIM.qh[s]; e += SIM.el[s]; hzs += SIM.hz[s]; fl += SIM.flow[s]; rt += SIM.ret[s]; if (SIM.cop[s] > 0) { cs += SIM.cop[s]; nc++; } lp += SIM.lpm[s]; } else e += 0.012; }
      const m0 = SIM.mode[ix(t)], mode = on === 0 ? 'off' : m0 === 1 ? 'low' : 'normal';
      const pel = e / 3, pr = allIn(rawPrice(t)), c = nc ? cs / nc : null, hzMax = Math.max(stepHz(a), stepHz(readingOn(a))), qmx = qAt(hzMax, a);
      const flow = on ? fl / on + OFFS : null, ret = on ? rt / on + OFFS : null;
      rows.push({ start: new Date(t * 1000).toISOString(), t_room: +(roomSim(te) + dev * Math.exp(-(te - now) / (6 * H))).toFixed(2), tmin: +b.lo.toFixed(3), target: TARGET, tmax: b.hi, hmin: +b.hlo.toFixed(3), hmax: b.hhi,
        q: +(q / 3 * 0.97).toFixed(2), q_set: +(q / 3).toFixed(2), flow: flow && +flow.toFixed(1), water: +(on ? (fl + rt) / (2 * on) + OFFS : SIM.flow[ix(te)] + OFFS).toFixed(1), mode, cop: c && +c.toFixed(2),
        start_ramp: false, p_el: +pel.toFixed(3), price: +pr.toFixed(4), price_est: t >= known, cost: +(pel * pr * 0.25).toFixed(4),
        t_out: +o.toFixed(1), irr: Math.round(irr(t + 450)), wind: +wind(t + 450).toFixed(1), hz: on ? Math.round(hzs / on) : 0, rh: Math.round(rh(t + 450)), q_max: +qmx.toFixed(2), q_max_off: +q72(a).toFixed(2),
        q_limit: null, hz_limit: null, q_max_cond: +qmx.toFixed(2), hz_max: hzMax, hz_max_off: stepHz(a), p_el_max: +(qmx / copOf(waterFor(qmx, TARGET), a, hzMax)).toFixed(3), p_el_limit: null,
        water_target: on ? Math.round(flow + 1) : 20, pump_lpm: on ? +(lp / on).toFixed(1) : 0, ret: ret && +ret.toFixed(1) });
    }
    return rows;
  }
  // the heat balance per outdoor temperature (fit_status.heat_balance) from the same house and heat pump
  function heatBalance() {
    const ua = (w) => HL + HLW * w, dem = (t, w, sun) => Math.max(0, ua(w) * (TARGET - t) - GAIN - GSUN * sun);
    const most = (t, alt) => qAt(stepHz(alt ? readingOn(t) : t), t);
    const cross = (w, sun, alt) => { for (let t = 20; t >= -20; t -= 0.1) if (dem(t, w, sun) > most(t, alt)) return +t.toFixed(1); return null; };
    const hb = { target: TARGET, wind_kmh: [15, 30], sun_wm2: 80, flow_ref: 35, flow_max: 45, capacity: 'learned', climate_years: 30, points: [], max_room: [], climate: [],
      radiators_kw: +(EU * Math.pow(45 - 3 - TARGET, EN)).toFixed(2), short_below: cross(15, 0, false), short_below_alt: cross(15, 0, true), short_below_hp: cross(15, 0, true),
      short_below_range: [cross(5, 80, false), cross(30, 0, false)], short_below_alt_range: [cross(5, 80, true), cross(30, 0, true)] };
    for (let t = -20; t <= 20; t++) {
      hb.points.push([t, +dem(t, 15, 0).toFixed(2), +dem(t, 30, 0).toFixed(2), +most(t, false).toFixed(2), +most(t, true).toFixed(2), +dem(t, 5, 80).toFixed(2)]);
      const mr = (w, sun) => +Math.min(30, t + (most(t, true) + GAIN + GSUN * sun) / ua(w)).toFixed(1);
      hb.max_room.push([t, mr(15, 0), mr(30, 0), mr(5, 80)]);
      hb.climate.push([t, +(365 / (Math.sqrt(TAU) * 6.5) * Math.exp(-Math.pow(t - 10.5, 2) / (2 * 42.25))).toFixed(2), 0]);
    }
    return hb;
  }
  // the flow temperature the house needs in steady state (the panel's neededFlow), for the heating curves
  const neededFlow = (t) => { const q = HL * (TARGET - t) - GAIN; return q <= 0 ? TARGET : TARGET + Math.pow(q / EU, 1 / EN) + q / (4.186 / 60 * LPM) / 2; };

  function states(now, opts = {}) {
    const S = {}, iso = (t) => new Date(t * 1000).toISOString();
    const set = (id, state, attributes = {}) => { S[id] = { entity_id: id, state: state == null ? 'unknown' : String(state), attributes, last_changed: iso(now), last_updated: iso(now) }; };
    for (const [id, f] of Object.entries(FN)) { const v = f(now); set(id, typeof v === 'number' ? +v.toFixed(3) : v, { unit_of_measurement: UNITS[id] || undefined, state_class: 'measurement' }); }
    for (const k of ['flow_temperature', 'return_temperature']) S['sensor.wpo_corrected_' + k].attributes.water_offset_k = 2.3;
    Object.assign(S['sensor.wpo_outdoor_air'].attributes, { base: 'Open-Meteo', base_c: +out(now).toFixed(2), offset_k: +(air(now) - out(now)).toFixed(2) });
    const pl = plan(now);
    const hb = heatBalance();
    const val = []; for (let i = 168; i > 0; i--) { const t = Math.floor(now / H) * H - i * H, m = room(t), d0 = Math.floor((t + H) / D) * D - H; let e = 0;
      for (let u = d0; u < t; u += H) e += (0.9 * miss(u) * (hsh(Math.floor(u / D) + 77) < 0.5 ? -1 : 1) + 0.1 * (2 * hsh(u / H) - 1)) * 0.03;
      val.push({ start: iso(t), measured: +m.toFixed(2), model: +(room(d0) + (roomSim(t) - roomSim(d0)) + e).toFixed(2) }); }
    const fittedAt = iso(now - 5 * H);
    set('sensor.wpo_plan_heat', pl[0].q_set, { unit_of_measurement: 'kW', message: 'ok', generated_at: iso(now - 300), expected_heat_now_kw: pl[0].q, plan: pl, water_offset_k: 2.3, horizon_end: pl[pl.length - 1].start });
    set('sensor.wpo_plan_flow', pl[0].flow, { unit_of_measurement: '°C' });
    set('sensor.wpo_plan_status', 'ok, 48 h, 18.25 h on forecast');
    set('sensor.wpo_fit_status', 'ok', { message: 'ok; heat measured with House heat power (231 h)', fitted_at: fittedAt, hours_house: 958, house_rmse_24h: +fitRmse(now).toFixed(3), validation: val, heat_balance: hb,
      start_profile: [0, 5, 10, 15, 20, 30].map((m, i) => ({ minute: m, heat: [0.55, 0.86, 0.95, 0.98, 0.99, 1][i], elec: 1 })) });
    const bn = bounds(now); set('sensor.wpo_comfort_target', +bn.lo.toFixed(2), { unit_of_measurement: '°C', min: +bn.lo.toFixed(3), max: bn.hi, hard_min: +bn.hlo.toFixed(3), hard_max: bn.hhi, target: TARGET, room_reading: +room(now).toFixed(3), room_estimate: +roomEst(now).toFixed(3) });
    set('sensor.wpo_water_target', FN['sensor.wpo_water_target'](now), { unit_of_measurement: '°C', reason: pl[0].mode === 'off' ? 'planned off' : 'planned heat ' + pl[0].q_set + ' kW' + (pl[0].mode === 'low' ? ' at minimum load' : ''), outlet: +outlet(now).toFixed(1),
      compressor_freq: hz(now), control_by: 'frequency', freq_estimate: hz(now), freq_estimate_sd: 0.8, freq_wanted: hz(now), freq_cap: null, decision: running(now) ? 'fhold' : 'off',
      check_clock: { known: true, next_check: '18:31:12', seconds_to_check: 23, steps_seen: 41 }, power_limit: {},
      recent_moves: [0, 1, 2, 3, 4, 5].map((k) => { const t = now - (k + 1) * 3100, f = Math.max(19, hz(t - 900)), g = Math.max(19, hz(t)); const d = new Date((t + H) * 1000); return { start: d.toISOString().slice(11, 19), dir: g < f ? 'down' : 'up', from_hz: f, to_hz: g, wanted_hz: g, seconds: 120 }; }) });
    set('sensor.wpo_steering', 'shadow', { log: [0, 1, 2].map((k) => ({ ts: iso(now - k * 1800), item: k === 1 ? 'alt' : 'target', action: k === 1 ? 'on' : 'set', value: 28 - k, dry_run: true })), paused_until: {} });
    set('sensor.wpo_health', 'ok', { reduced: [] });
    const day = pl.slice(0, 96), sum = (k) => day.reduce((s, r) => s + (r[k] || 0), 0), ec = +sum('cost').toFixed(2), sv = +(ec * saveFrac(now)).toFixed(2);
    set('sensor.wpo_plan_cost', ec, { unit_of_measurement: '€', baseline_cost: +(ec + sv).toFixed(2), saving: sv, heat_kwh: +(sum('q_set') / 4).toFixed(1), electricity_kwh: +(sum('p_el') / 4).toFixed(1), electricity_cost: ec, gas_cost: 0, gas_m3: 0 });
    set('sensor.wpo_plan_saving', sv, { unit_of_measurement: '€' }); set('sensor.wpo_saving_k_day', 0.35, { unit_of_measurement: '€/K·d' });
    set('sensor.wpo_water_loop_model', 0.205, { unit_of_measurement: 'kWh/K', water_mass: 0.205, emitter_u: EU, emitter_u_house: EU, emitter_n: EN, emitter_n_house: EN, fitted_at: iso(now - 5.1 * H),
      status: 'water 0.205 kWh/K, emitters U ' + EU + ' at n ' + EN + ', error 0.31 K over 154 h of heating', water_calibration: { offset_k: 2.35, note: 'water readings +2.5 K against the exchanger sensor', applied: true },
      circuit_now: { lpm_per_krpm: 7.9, shift: 0.01, changed: false }, inside_envelope: true });
    set('sensor.wpo_model', 'SDC0709J3E5', { name: 'WH-SDC0709J3E5 (split J, 9 kW)', support: { model: 'SDC0709J3E5', series: 'J', supported: true, oem_validated: false, user_validated: true, map_version: '2026.12.11-2', help_url: 'https://heronimonimo.github.io/HeishaOpt/supported-models/' }, frequency_steps: [{ reading_up_to: -11, max_hz: 95 }, { reading_up_to: null, max_hz: 72.5 }],
      alt_reading: { available: true, in_use: true, offset_k: ALT.offset_k, slope: ALT.slope, reading_offset_off: AIR.offset, state: altOn(now) ? 'on' : 'off' },
      frequency_limits: [-20, -15, -10, -7, -2, 2, 7, 12, 15, 20].map((t) => ({ outdoor_c: t, max_hz: t < -11 ? 95 : t < 5 ? 72.5 : 72, min_hz: 19, min_stable_hz: null, origin: t > 12 ? 'interpolated' : t === 2 || t === 7 ? 'series' : 'model' })) });
    const cLow = Math.round(neededFlow(-10) + OFFS), cHigh = Math.round(neededFlow(16) + OFFS);
    set('sensor.wpo_heat_curve', cLow + ' °C at -10 °C, ' + cHigh + ' °C from 16 °C', { curve: { outside_low: -10, target_high: cLow, outside_high: 16, target_low: cHigh }, flow_lpm: LPM, room: TARGET, coldest_outdoor: -10 });
    for (const [k, v] of Object.entries({ outside_low: -10, target_high: cLow + 3, outside_high: 15, target_low: cHigh + 2 })) set('number.hp_z1_heat_curve_' + k + '_temp', v, { unit_of_measurement: '°C', min: -20, max: 60, step: 1 });
    // the pump calibration (sensor.wpo_pump; heatpump/pump_live.py): a Grundfos-type pump, the speed at its floor up to
    // duty 80, then up with the duty; flow 8-18 l/min; the unit's electricity with the compressor off (8 W besides the
    // pump), measured with a little seeded noise; the curve p0 + p3·(rpm/2000)³ as the integration fits it
    if (!opts.noPumpCal) {
      const rpmOf = (d) => Math.max(1400, 1400 + (d - 80) * 37.5), flowOf = (r) => 0.0068 * r - 1.5, wOf = (r) => 20 + 14 * Math.pow(r / 2000, 3);
      const pts = []; for (let d = 76; d <= 116; d += 4) { const r = rpmOf(d) + Math.round((hsh(d) - 0.5) * 30); pts.push([d, r, +(flowOf(r) + (hsh(d + 1) - 0.5) * 0.3).toFixed(2), +(wOf(r) + (hsh(d + 2) - 0.5) * 1.2).toFixed(1)]); }
      const line = []; for (let d = 76; d <= 116; d += 2) { const r = rpmOf(d); line.push([+flowOf(r).toFixed(2), +wOf(r).toFixed(1)]); }
      set('sensor.wpo_pump', 107, { steering: true, state: 'steered', user_duty: 96, wanted: 107, flow_now: +lpm(now).toFixed(1), calibrated: iso(now - 9 * D), points: pts, curve_line: line, aux_w: 8,
        curve: { rpm: 'max(1400, -1600 + 37.5·duty)', flow_l_min: '0.00680·rpm -1.50', pump_w: '20.0 + 14.0·(rpm/2000)³', floor_duty: 80, max_duty: 116 }, electricity: { basis: 'calibration' },
        calibration: '09-12 03:10: done, 11 points' });
    }
    set('sensor.wpo_activity', 'idle', { fit: { state: 'done', finished: fittedAt, duration_s: 41, result: 'ok' }, pump_calibration: { state: 'running', message: 'running since 14:02: duties 80..116', progress: { phase: 'measuring', point: 4, of: 10, minutes_left: 6.6 }, pump_mode: 'DeltaT' } });
    Object.assign(S['sensor.wpo_corrected_flow_rate'].attributes, { flow_sensor: { zero_offset_lpm: 0.72 } });
    set('sensor.wpo_unit_map', 'in use', { status: 'fitted model J (round R0), in use', unit_map: { source: 'unit map', map_version: '2026.12.11-2' }, now: running(now) && !dhw(now) ? { power_kw: +elec(now).toFixed(2), hz: hz(now), heat_kw: +heat(now).toFixed(2), power_measured_kw: +(elec(now) * 1.03).toFixed(2), hz_measured: hz(now), heat_map_kw: +(heat(now) * 1.02).toFixed(2) } : null, last_day: { minutes: 1190, power_model_kwh: 21.4, power_measured_kwh: 22.0, bias_pct: -3, heat_bias_pct: 2 } });
    set('sensor.wpo_alt_sensor', altOn(now) ? 'on' : 'off', { reason: altOn(now) ? 'on: the plan needs more than 72.5 Hz gives' : 'not needed: the plan stays under the limit without it',
      defrost_guard: { status: 'ok', reason: 'the defrost guard matches', checked_at: iso(now - 3 * 3600), failed_checks: 0, heishamon: 'http://192.0.2.10', rules_version: 'heishaopt_r1_0123abcd', rules_found: 'heishaopt_r1_0123abcd', refused: null, boost_switched_off: null } });
    set('sensor.wpo_sources', 37, {}); set('sensor.wpo_second_heat_source', 'off', {});
    set('sensor.wpo_heat_pump_error', opts.hpError ? 'H62' : 'ok', opts.hpError ? { code: 'H62', meaning: 'Water flow switch abnormality', reported: 'H62', first_seen: iso(now - 2 * H), last_seen: iso(now - 60), source: 'Panasonic service manual PAPAMY2003034CE, 19.4 Error Codes Table, p.164-165' } : { reported: 'no error', history: [] });
    for (const [k, v, mn, mx, st, u] of [['target_temp', TARGET, 15, 25, 0.25, '°C'], ['soft_band', SOFT, 0, 2, 0.05, 'K'], ['hard_band', HARD, 0, 3, 0.05, 'K'], ['night_reduction', NRED, 0, 5, 0.1, 'K'],
      ['night_transition_min', TRANS * 60, 0, 480, 15, 'min'], ['power_limit', 0, 0, 10000, 50, 'W'], ['power_limit_plan', 0, 0, 10000, 50, 'W'], ['hybrid_gas_price', 1.4, 0, 5, 0.01, '€'],
      ['markup', 0.02, 0, 1, 0.001, '€/kWh'], ['energy_tax', 0.0916, 0, 1, 0.0001, '€/kWh'], ['vat', 21, 0, 50, 1, '%'], ['flow_min', 20, 15, 40, 1, '°C'], ['flow_max', 45, 25, 60, 1, '°C'],
      ['target_low', 20, 15, 40, 1, '°C'], ['fallback_target', 35, 20, 60, 1, '°C'], ['min_on', 15, 0, 240, 5, 'min'], ['min_off', 15, 0, 120, 5, 'min'], ['pump_min_flow', 10, 5, 30, 0.5, 'L/min'], ['pump_max_flow', 0, 0, 60, 0.5, 'L/min'],
      ['tank_floor', 40, 40, 55, 1, '°C'], ['tank_target_normal', 48, 40, 60, 1, '°C'], ['tank_target_max', 53, 40, 55, 1, '°C'], ['tank_min_run', 30, 15, 120, 15, 'min'],
      ['pump_dt_k', 3.2, 1, 10, 0.1, 'K'], ['heater_kw', 0, 0, 9, 1, 'kW'], ['alt_offset_k', -6, -15, 5, 0.1, 'K'], ['alt_slope', -0.16, -1, 1, 0.01, 'K/K'], ['fit_days', 40, 7, 120, 1, 'd'],
      ['hybrid_boiler_min_kw', 4, 0, 50, 0.5, 'kW'], ['hybrid_boiler_max_kw', 20, 0, 50, 0.5, 'kW'], ['hybrid_min_on', 0, 0, 240, 5, 'min'], ['hybrid_min_off', 0, 0, 240, 5, 'min'],
      ['hybrid_gas_kwh_m3', 9.77, 1, 15, 0.01, 'kWh'], ['hybrid_boiler_eff', 90, 50, 110, 1, '%'], ['hybrid_cop_7', 1, 1, 6, 0.1, ''], ['hybrid_cop_m7', 1, 1, 6, 0.1, ''], ['hybrid_boiler_flow_max', 60, 30, 80, 1, '°C'],
      ['p_heat_loss', HL, 0, 1, 0.001, 'kW/K'], ['p_heat_loss_wind', HLW, 0, 1, 0.0001, ''], ['p_thermal_mass', CAP, 0, 100, 0.1, 'kWh/K'], ['p_internal_heat_gain', GAIN, -5, 5, 0.01, 'kW'],
      ['p_sun_heat_gain', GSUN, 0, 1, 0.001, ''], ['p_mass_coupling', 4.4, 0, 20, 0.01, ''], ['p_water_mass', 0.21, 0, 50, 0.01, ''], ['p_water_resistance', 0.3, 0, 10, 0.001, 'K/kW'], ['p_off_drop', 0.19, 0, 2, 0.01, 'K'],
      ['p_emitter_u', EU, 0, 5, 0.001, ''], ['p_emitter_n', EN, 1, 2, 0.05, ''], ['p_air_offset', 0.39, -5, 5, 0.01, 'K'], ['p_air_sun', 0.15, -5, 5, 0.01, 'K'], ['p_air_wind', -0.58, -5, 5, 0.01, 'K']])
      if (NUM_ENTITIES.includes(k)) set('number.wpo_' + k, v, { min: mn, max: mx, step: st, mode: 'box', unit_of_measurement: u || undefined });
      else if (k.startsWith('p_')) LEARNED[k.slice(2)] = v; else WS_SETTINGS[k] = v;
    WS_SETTINGS.dhw_from = '00:00'; WS_SETTINGS.dhw_until = '00:00'; WS_SETTINGS.control_dhw_only = false;
    for (const [k, v] of [['price_incl', 'off'], ['price_forecast', 'on'], ['fit_auto_apply', 'on'], ['control_target', 'on'], ['control_curve', 'on'], ['control_hp_off', 'on'], ['control_pump', 'on'],
      ['control_heater', 'off'], ['plan_hot_water', 'off'], ['use_alt', 'on'], ['control_alt', 'on'], ['correct_water_temps', 'on'], ['hybrid', opts.hybridSource ? 'on' : 'off'], ['hybrid_parallel', 'off'], ['hybrid_available', 'on'], ['hybrid_modulating', 'on']]) { if (SW_ENTITIES.includes(k)) set('switch.wpo_' + k, v); else WS_SETTINGS[k] = v === 'on'; }
    // step 8: the Model and the hybrid source are setup settings (Reconfigure), no entities
    set('select.wpo_mode', 'shadow', { options: ['off', 'shadow', 'on'] }); WS_SETTINGS.hp_model = 'auto'; WS_SETTINGS.hybrid_source = opts.hybridSource || 'gas_boiler';
    set('time.wpo_day_start', '0' + DAY0 + ':00:00'); set('time.wpo_night_start', NIGHT0 + ':00:00');
    for (const k of ['fit_now', 'apply_fit', 'replan_now', 'calibrate_pump', 'pump_max_duty_mode']) set('button.wpo_' + k, iso(now - D));
    set('select.hp_pump_flowrate_mode', 'DeltaT', { options: ['DeltaT', 'Maximum flow'] });   // #72: the panel offers the switch
    return S;
  }
  // step 8 (docs/settings-placement.md): only the daily-use settings are entities; the setup and Configure settings
  // come with panel_data (settings), the learned values too (learned)
  const NUM_ENTITIES = ['target_temp', 'soft_band', 'hard_band', 'night_reduction', 'night_transition_min', 'power_limit', 'power_limit_plan', 'hybrid_gas_price'];
  const SW_ENTITIES = ['control_target', 'control_curve', 'control_hp_off', 'control_pump', 'control_heater', 'plan_hot_water', 'hybrid_available'];
  const WS_SETTINGS = {}, LEARNED = {};
  // the Settings tab's editors (ha/panel_settings.py): a few metas of each place and the entry's own choices
  const SETTING_META = { markup: { dom: 'number', place: 'setup', min: 0, max: 1, step: 0.0001, unit: '€/kWh' }, tariff: { dom: 'select', place: 'setup', options: ['dynamic', 'fixed', 'two_rate'] },
    hp_model: { dom: 'select', place: 'setup', options: ['auto', 'SDC0709J3E5'] }, hybrid_source: { dom: 'select', place: 'setup', options: ['gas_boiler', 'electric_element', 'pellet_stove', 'airco'] },
    flow_max: { dom: 'number', place: 'options', min: 25, max: 65, step: 0.5, unit: '°C' }, use_alt: { dom: 'switch', place: 'options' },
    p_heat_loss: { dom: 'number', place: 'learned', min: 0.01, max: 2, step: 0.001, unit: 'kW/K' }, hide_panel: { dom: 'switch', place: 'panel' } };
  const OPTIONS_VIEW = { sources: { room: 'sensor.living_room_temperature' }, device: null, host: null, schedules: [{ entity_id: 'schedule.cooking', kw: 2 }], heat_sources: [],
    hide_panel: false, schedules_key: 'power_schedules', heat_sources_key: 'heat_sources', device_label: 'HeishaMon device',
    source_info: [{ key: 'room', label: 'Room temperature', domains: ['sensor'], required: true }, { key: 'price', label: 'Electricity price', domains: ['sensor'], required: true }] };
  const SOURCES = { room: 'sensor.living_room_temperature', outdoor: 'sensor.hp_outside_temp',
    price: 'sensor.nordpool_kwh', heat_power: 'sensor.wpo_heat_power', elec_power: 'sensor.hp_s0_watt', outlet: 'sensor.hp_main_outlet_temp', inlet: 'sensor.hp_main_inlet_temp',
    pump_flow: 'sensor.hp_pump_flow', compressor_freq: 'sensor.hp_compressor_freq', three_way_valve: 'sensor.hp_three_way_valve', defrost: 'switch.hp_defrost',
    outdoor_hp: 'sensor.hp_outside_temp', fan_speed: 'sensor.hp_fan1_motor_speed', discharge_temp: 'sensor.hp_discharge_temp', expansion_valve: 'sensor.hp_expansion_valve', eva_outlet: 'sensor.hp_eva_outlet_temp',
    dhw_installed: 'binary_sensor.hp_dhw_installed', outdoor_pipe: 'sensor.hp_outside_pipe_temp',
    heater_on: 'binary_sensor.hp_heater_on', inside_pipe: 'sensor.hp_inside_pipe_temp', high_pressure: 'sensor.hp_high_pressure', hex_outlet: 'sensor.hp_main_hex_outlet_temp',
    pump_mode: 'select.hp_pump_flowrate_mode' };

  // the measured saving per day (history/saving.py) for the last 60 days: a few days not compared
  function savingDays(now) {
    const days = [];
    for (let k = 60; k >= 1; k--) {
      const t = now - k * D, date = new Date(t * 1000 + H * 1000).toISOString().slice(0, 10), d0 = Math.floor((t + H) / D) * D - H;
      if (k % 17 === 5) { days.push({ date, status: 'missing', reason: k % 2 ? 'only 64 % of the day measured' : 'no price for 13:00' }); continue; }
      const meas = dayCost(d0), f = saveFrac(d0 + 12 * H) + 0.04 * (hsh(k + 79) - 0.5), base = meas / (1 - f), sv = +(base - meas).toFixed(3);
      days.push({ date, status: 'ok', saving: sv, saving_kwh: +(sv / 0.3).toFixed(2), baseline_cost: +base.toFixed(3), measured_cost: +meas.toFixed(3), factor: 1.02 });
    }
    return { version: 1, updated_at: new Date(now * 1000).toISOString(), message: '1 day(s) computed, 1 compared', days };
  }
  // the Energy flows card (ha/energy_flow.py): the last 24 h (measured, hourly means) and the plan's next 24 h from the
  // same simulation; the house's balance from the same house (sun, people, losses through the walls and by wind) as
  // the integration computes it: stored = in − out, so it closes; its split from the room's change × the heat capacity
  const MASS_K = 4.4 * 12;                                                      // kWh/K of the walls and floors (Hm × 12 h)
  const TM = new Float64Array(N); (function () { let m = SIM.tr[0]; for (let i = 0; i < N; i++) { m += (SIM.tr[i] - m) * (1 - Math.exp(-DT / (12 * H))); TM[i] = m; } })();
  const r3 = (v) => v == null ? null : Math.round(v * 1000) / 1000;
  function houseBal(room, o, w, ir, q, ch, tm) {
    const b = { emit_kw: r3(Math.max(0, q)), boiler_kw: 0, sun_kw: r3(GSUN * ir), internal_kw: GAIN, other_kw: 0, trans_kw: r3(HL * (room - o)), wind_kw: r3(HLW * w * (room - o)) };
    b.stored_kw = r3(b.emit_kw + b.boiler_kw + b.sun_kw + b.internal_kw + b.other_kw - b.trans_kw - b.wind_kw);
    if (ch != null) { b.stored_air_kw = r3(CAP * ch); b.stored_mass_kw = r3(b.stored_kw - b.stored_air_kw); }
    b.stored_kwh = +(CAP * (room - TARGET) + MASS_K * (tm - TARGET)).toFixed(4);
    return b;
  }
  // the house as a heat store (energy_balance.store_levels): kWh from the lower hard limit, the free band on it
  const storeOf = (b, h) => { if (!h) return null; const c = CAP + MASS_K, at = (v) => +(c * (v - b.hlo)).toFixed(3);
    return { kwh: +(h.stored_kwh + c * (TARGET - b.hlo)).toFixed(3), cap: at(b.hhi), lo: at(b.lo), hi: at(b.hi) }; };
  // the weather of each hour for the drawing (ha/energy_flow.py `sky`): a made-up 48 h with a bit of everything,
  // the hour index k from −24 (24 h ago) to 23
  const SKY = [[1, 0, 0, 0, 30000], [45, 0, 0, 0, 500], [3, 0, 0, 0, 9000], [53, 0.3, 0, 0, 7000], [63, 3.5, 0, 0, 5000], [95, 7.5, 0, 0, 4000],
    [81, 1.8, 0, 0, 9000], [2, 0, 0, 0, 25000], [0, 0, 0, 0, 40000], [3, 0, 0, 0, 15000], [75, 1.2, 1.6, 0, 1500], [85, 0.5, 0.4, 0, 3000]];
  // snow lying (m): builds up in the snow hours (k 16…23), and the day before still a thin layer melting (k −24…−17)
  const depthOf = (k) => k >= 16 ? 0.02 + 0.01 * (k - 16) : k < -16 ? 0.04 - 0.005 * (k + 24) : 0;
  const skyOf = (k) => { const [code, rain, snow, , vis] = SKY[((k + 24) >> 2) % SKY.length]; return { code, rain, snow, vis, depth: depthOf(k),
    cloud: code === 0 ? 5 : code === 1 ? 25 : code === 2 ? 55 : code === 45 ? 100 : code >= 3 ? 95 : 50 }; };
  function energyFlow(now, fitted) {
    const frames = [], h0 = Math.floor(now / H) * H, n = H / DT, iso = (t) => new Date(t * 1000).toISOString();
    for (let k = -24; k < 24; k++) {
      const t = h0 + k * H, i0 = ix(t), plan = k >= 0, m = t + 1800;
      let q = 0, qw = 0, el = 0, hzs = 0, fl = 0, rt = 0, lp = 0, rm = 0;
      for (let j = 0; j < n; j++) { const s = i0 + j; q += SIM.qh[s]; qw += SIM.qw[s]; el += SIM.el[s]; hzs += SIM.hz[s]; fl += SIM.flow[s]; rt += SIM.ret[s]; lp += SIM.lpm[s]; rm += SIM.tr[s]; }
      q /= n; qw /= n; el /= n; rm /= n;
      const heat = q + qw, on = heat > 0.05 && el > 0.02, b = bounds(m);
      frames.push({ ts: iso(t), kind: plan ? 'plan' : 'measured', hours: plan ? 1 : undefined, t_out: +out(m).toFixed(2), t_air: +air(m).toFixed(2), wind: +wind(m).toFixed(1), irr: Math.round(irr(m)), rh: Math.round(rh(m)),
        room: +rm.toFixed(2), target: TARGET, tmin: +b.lo.toFixed(2), tmax: b.hi, hmin: +b.hlo.toFixed(2), hmax: b.hhi, p_limit: plan && hod(m) >= 17 && hod(m) < 20 ? 2.0 : null,
        heat_kw: r3(heat), elec_kw: r3(el), air_kw: on ? r3(heat - el) : null, cop: on ? +(heat / el).toFixed(2) : null, house_kw: r3(q), dhw_kw: plan ? null : r3(qw),
        hz: +(hzs / n).toFixed(1), flow: +(fl / n).toFixed(2), ret: +(rt / n).toFixed(2), lpm: +(lp / n).toFixed(2), boiler_kw: 0,
        house: fitted ? houseBal(rm, out(m), wind(m), irr(m), q, roomSim(t + H) - roomSim(t), TM[ix(m)]) : null });
      frames[frames.length - 1].store = storeOf(b, frames[frames.length - 1].house);
      frames[frames.length - 1].sky = skyOf(k);
    }
    const rq = dhw(now) ? 0 : EU * Math.pow(Math.max(0, (flowC(now) + retC(now)) / 2 - roomSim(now)), EN), bn = bounds(now);
    const hNow = fitted ? houseBal(roomSim(now), out(now), wind(now), irr(now), rq, null, TM[ix(now)]) : null;
    return { fitted, meter: false, hybrid: false, hybrid_source: null, mass_kwh_k: CAP, frames,
      now: { ts: iso(now), kind: 'now', t_out: +out(now).toFixed(2), wind: +wind(now).toFixed(1), irr: Math.round(irr(now)), rh: Math.round(rh(now)), target: TARGET, tmin: +bn.lo.toFixed(2), tmax: bn.hi, hmin: +bn.hlo.toFixed(2), hmax: bn.hhi, room: +roomEst(now).toFixed(2),
        radiators_kw: r3(rq), house_kw: r3(SIM.qh[ix(now)]), dhw_kw: r3(SIM.qw[ix(now)]), emit_from: 'radiators', house: hNow, store: storeOf(bn, hNow), sky: skyOf(0) } };
  }
  function sample(eid, t) { const f = FN[eid]; if (!f) return null; const v = f(t); return typeof v === 'number' ? +v.toFixed(3) : v; }
  function makeFakeHass(opts = {}) {
    const now = () => Date.now() / 1000;
    const hass = {
      states: states(now(), opts), config: { time_zone: 'Europe/Amsterdam', unit_system: { temperature: '°C' } }, themes: { darkMode: !!opts.dark }, user: { is_admin: true }, language: 'en', locale: { language: 'en', time_format: '24' },
      calls: [], wsSettings: WS_SETTINGS,
      async callWS(msg) {
        if (msg.type === 'wp_optimizer/panel_data') {
          const ents = {}; for (const id of Object.keys(hass.states)) { const m = id.match(/^\w+\.wpo_(.+)$/); if (m) ents[m[1]] = id; }
          return { version: 'preview', entry_id: 'preview', currency: opts.currency || { code: 'EUR', sign: '€', sub: 'ct', after: false }, hot_water: true /* DHW installed (TOP100) on: a tank (#39) */, sources: SOURCES, entities: ents, attributes: {}, settings: Object.assign({ mode: 'shadow' }, WS_SETTINGS), learned: LEARNED, setting_meta: SETTING_META, options: OPTIONS_VIEW, defrost_guard: { status: 'ok', marker: 'heishaopt_r1_0123abcd', rules: 'on heishaopt_r1_0123abcd then\n   #hoRules = 1;\nend\n\non deice then\n   (preview)\nend\n' }, tariff: opts.tariff || { kind: 'dynamic', text: 'dynamic tariff' }, price_now: { base: 0.0892, base_from: 'from sensor.nordpool_kwh_nl_eur', incl: false, markup: 0.0182, energy_tax: 0.0916, ex_vat: 0.209, vat_pct: 21, vat: 0.04389, all_in: 0.25289 }, report: { url: 'https://github.com/Heronimonimo/HeishaOpt/issues/new?template=heat_pump_report.yml', text: '```yaml\nheishaopt_model_report: 1\nmodel: "SDC0709J3E5"\n```', model: true, frequency: false }, air: AIR, notices: opts.notices || [], saving: savingDays(now()), energy_flow: energyFlow(now(), !opts.notFitted) };
        }
        if (/^wp_optimizer\/set_(setting|list)$/.test(msg.type)) {   // the Settings tab's editors (setup values: Reconfigure)
          hass.calls.push(['ws', msg.type, msg]);
          if (msg.type === 'wp_optimizer/set_setting' && (SETTING_META[msg.key] || {}).place === 'setup') throw new Error(msg.key + ' is set during setup');
          if (msg.type === 'wp_optimizer/set_setting') WS_SETTINGS[msg.key] = msg.value;
          return { ok: true };
        }
        if (msg.type === 'wp_optimizer/heishamon') {                    // the HeishaMon setup and rules (a pretend HeishaMon)
          hass.calls.push(['ws', msg.type, msg]);
          const R = { setup_check: { host: '192.0.2.10', lines: ['Installer settings: on', 'Publish rule executions to MQTT: off'], off: ['Publish rule executions to MQTT'] },
            setup_turn_on: { host: '192.0.2.10', done: true, ok: true, result: 'turned on: Publish rule executions to MQTT' },
            rules_view: { marker: 'heishaopt_r1_0123abcd', rules: 'on heishaopt_r1_0123abcd then\nend\n', state: 'ok', mode_on: false },
            rules_check: { kind: 'own', marker: 'heishaopt_r1_0123abcd', foreign: [], what: 'HeishaMon holds HeishaOpt\'s rules heishaopt_r0_89abcdef; they are replaced by heishaopt_r1_0123abcd and read back.' },
            rules_install: { ok: true, result: '- Read back: the same as sent\n- Rules running (rules/state): yes' } };
          if (!R[msg.action]) throw new Error(msg.action + ' is not a HeishaMon action');
          return R[msg.action];
        }
        if (msg.type === 'wp_optimizer/weather_past') {                 // the stored Open-Meteo hours (ha/panel.py weather_past)
          const rows = [], b = Math.min(msg.end, now());
          for (let t = Math.ceil(msg.start / H) * H; t <= b; t += H) rows.push([t, +wind(t).toFixed(1), Math.round(irr(t)), Math.round(rh(t))]);
          return { rows };
        }
        if (msg.type === 'history/history_during_period') {
          const a = Date.parse(msg.start_time) / 1000, b = Math.min(Date.parse(msg.end_time) / 1000, now()), r = {}, step = b - a > 3 * D ? 300 : 60;
          for (const id of msg.entity_ids) {
            if (id === 'sensor.wpo_comfort_target' && !msg.no_attributes) { const rows = []; for (let t = Math.floor(a / 900) * 900; t < b; t += 900) { const bn = bounds(Math.max(t, a)); rows.push({ s: String(+bn.lo.toFixed(3)), a: { min: +bn.lo.toFixed(3), max: bn.hi, hard_min: +bn.hlo.toFixed(3), hard_max: bn.hhi, room_estimate: +roomEst(Math.max(t, a)).toFixed(3) }, lu: Math.max(t, a) }); } r[id] = rows; continue; }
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
  root.fakeEnergyFlow = energyFlow;
})(typeof window !== 'undefined' ? window : globalThis);
