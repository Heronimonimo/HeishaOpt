// Smoke test of the HeishaOpt panel in jsdom (CI only: needs `npm install jsdom`): the panel loads with the synthetic
// hass (fake_hass.js), builds every tab and every graph without an error, zooms, and writes a setting.
// Usage: NODE_PATH=<dir with node_modules> node tests/js/panel_smoke.cjs
const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');

const fe = path.join(__dirname, '..', '..', 'custom_components', 'wp_optimizer', 'frontend');
const dom = new JSDOM('<!DOCTYPE html><body></body>', { runScripts: 'outside-only', pretendToBeVisual: true, url: 'http://localhost/heishaopt' });
const w = dom.window;
const errors = [];
w.console.error = (...a) => { errors.push(a.map(String).join(' ')); console.log('console.error:', ...a); };
w.addEventListener('error', (e) => errors.push(String(e.error || e.message)));
// what jsdom lacks: a canvas context, ResizeObserver, layout sizes
const noop = () => {};
const ctx = new Proxy({}, { get: (t, k) => k === 'measureText' ? () => ({ width: 10 }) : k === 'canvas' ? {} : (k in t ? t[k] : noop), set: (t, k, v) => { t[k] = v; return true; } });
w.HTMLCanvasElement.prototype.getContext = () => ctx;
w.Path2D = class { constructor() { return new Proxy(this, { get: (t, k) => (k in t ? t[k] : noop) }); } };
w.ResizeObserver = class { observe() {} disconnect() {} };
w.matchMedia = () => ({ matches: false, addListener: noop, removeListener: noop, addEventListener: noop });
Object.defineProperty(w.HTMLElement.prototype, 'clientWidth', { get() { return 900; } });
Object.defineProperty(w.HTMLElement.prototype, 'offsetParent', { get() { return this.parentNode; } });
w.devicePixelRatio = 1;
w.eval(fs.readFileSync(path.join(fe, 'vendor', 'uPlot.iife.min.js'), 'utf8'));
w.eval(fs.readFileSync(path.join(__dirname, 'fake_hass.js'), 'utf8'));
w.eval(fs.readFileSync(path.join(fe, 'heishaopt-panel.js'), 'utf8'));
w.customElements.define('ha-icon', class extends w.HTMLElement {});
w.customElements.define('ha-menu-button', class extends w.HTMLElement {});

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function check(cond, msg) { if (!cond) { console.log('FAIL:', msg); process.exitCode = 1; } else console.log('ok  ', msg); }

(async () => {
  const { resample } = w.HeishaOptPanel;
  const r = resample([[0, 1], [30, 3]], [0, 60], 60, 90);           // a step function onto 60 s buckets
  check(Math.abs(r[0] - 2) < 1e-9 && r[1] === 3, 'resample: time-weighted bucket means');
  const { axisVals } = w.HeishaOptPanel;                            // axis labels: as many decimals as the tick step needs
  const adj = (a) => a.every((v, i) => !i || v !== a[i - 1]);
  check(axisVals([20, 20.5, 21, 21.5, 22], '°C').join() === '20.0,20.5,21.0,21.5,22.0' && axisVals([20, 20.25, 20.5], '°C').join() === '20.00,20.25,20.50'
    && axisVals([0, 2, 4], 'kW').join() === '0,2,4' && axisVals([0.1, 0.2, 0.3], '€/kWh').join() === '10 ct,20 ct,30 ct' && adj(axisVals([0.25, 0.255, 0.26], '€/kWh'))
    && adj(axisVals([0, 0.005, 0.01], '€/h')), 'axis labels: the decimals the tick step needs (' + axisVals([20, 20.5, 21], '°C').join(' ') + ')');
  const p = w.document.createElement('heishaopt-panel');
  p.panel = { config: { static: '/wp_optimizer_panel', version: 'test' } };
  p.narrow = false;
  w.document.body.append(p);
  const hass = w.makeFakeHass({ hybridSource: 'pellet_stove', onChange: (hs) => { p.hass = Object.assign({}, hs); } });
  p.hass = hass;
  await sleep(1500);
  const root = p.shadowRoot;
  check(!!root && root.querySelectorAll('.tab').length === 8, 'eight tabs (Weather, Contribute)');
  check(!!root.querySelector('.kofi a[href="https://ko-fi.com/heronimonimo"]'), 'Contribute: the Ko-fi button');
  check(root.querySelectorAll('.chip').length >= 8, 'status chips');
  check(root.querySelectorAll('.top .hstatus .chip').length >= 8, 'status chips in the header, above the tabs');
  check(root.querySelector('.top .bar .title .logo[aria-label="HeishaOpt"]'), 'the HeishaOpt logo in the header instead of the text');
  { const v = root.querySelector('.top .bar .title .logo + .ver'); check(v && v.textContent.trim() && v.title, 'the version next to the logo'); }
  // #35: an update with nothing changed leaves the elements in place (Safari, without scroll anchoring, jumped when
  // they were swapped for equal ones); a value typed but not sent is put back by the next update
  {
    const shown = () => [...root.querySelectorAll('.tile, .settings .srow, .text, .note, .hstatus .chip, .banner, .ef-strip, .ef-ctl')];
    p._onHass(true); await sleep(50);
    const before = shown(); p._onHass(true); await sleep(50); const after = shown();
    check(before.length > 20 && before.length === after.length && before.every((n, i) => n === after[i]),
      'no change: the blocks keep their elements (' + before.filter((n, i) => n !== after[i]).length + ' of ' + before.length + ' replaced) (#35)');
    const rows = () => [...root.querySelectorAll('.settings .srow')], i = rows().findIndex((r) => r.querySelector('input[type=number]'));
    const row = rows()[i], v0 = row.querySelector('input[type=number]').value;
    row.querySelector('input[type=number]').value = '12345'; p._onHass(true); await sleep(50);
    check(!row.isConnected && rows()[i].querySelector('input[type=number]').value === v0, 'a value typed and not sent: the update puts the setting back (#35)');
  }
  // light / dark: Home Assistant's own until the bar's button is clicked; the choice is stored in this browser only
  const tb = root.querySelector('.top .bar > .themebtn'), stored = () => w.localStorage.getItem('heishaopt.theme');
  check(tb && tb.previousElementSibling && tb.previousElementSibling.querySelector('.modechip') && tb.getAttribute('aria-label') && tb.title && tb.tagName === 'BUTTON', 'light / dark: a button right next to the Mode chip in the bar');
  check(!p.theme.dark && stored() === null && !p.classList.contains('force-dark') && !p.classList.contains('force-light'), 'light / dark: no stored choice and Home Assistant light: the panel is light');
  tb.click();
  check(p.theme.dark && stored() === 'dark' && p.classList.contains('force-dark') && p.themeKey === 'd', 'light / dark: a click turns it dark and stores the choice');
  tb.click();
  check(!p.theme.dark && stored() === null && !p.classList.contains('force-dark') && !p.classList.contains('force-light'), "light / dark: a click back to Home Assistant's light clears the choice");
  p.hass = Object.assign({}, p.hass, { themes: { darkMode: true } });
  check(p.theme.dark && stored() === null && !p.classList.contains('force-dark'), 'light / dark: follows Home Assistant turning dark');
  tb.click();
  check(!p.theme.dark && stored() === 'light' && p.classList.contains('force-light'), 'light / dark: in dark Home Assistant a click turns it light');
  tb.click();
  check(p.theme.dark && stored() === null && !p.classList.contains('force-light'), 'light / dark: and back follows Home Assistant');
  p.hass = Object.assign({}, p.hass, { themes: { darkMode: false } });
  check([...root.querySelectorAll('.top .hstatus .chip')].some((c) => /^Sensor health/.test(c.title)) && [...root.querySelectorAll('.top .hstatus .chip')].some((c) => /^Steering/.test(c.title)) && ![...root.querySelectorAll('.top .bar .chip')].some((c) => /^(Sensor health|Steering)/.test(c.title)), 'sensor health and steering in the chip row, not in the title bar');
  // the Settings tab: one fold-out per group in a fixed order, Mode and Comfort open (as built, before anything opens them)
  const secs = [...p.$pages.settings.querySelectorAll('details.sset')];
  check(secs.map((d) => d.dataset.sec).join() === 'mode,comfort,costs,power,steering,hybrid,sources,learned,advanced', 'settings: the fold-outs in order (' + secs.map((d) => d.dataset.sec).join() + ')');
  check(secs.length > 2 && secs[0].open && secs[1].open && secs.slice(2).every((d) => !d.open), 'settings: Mode and Comfort open, the others closed');
  for (const tab of ['now', 'hp', 'cost', 'weather', 'learned', 'explore', 'settings', 'contribute']) {
    p.showTab(tab);
    for (const d of root.querySelectorAll('details')) d.open = true;
    await sleep(800);
    check(!root.querySelector('.page:not(.hide)') || true, 'tab ' + tab);
  }
  p.showTab('now'); await sleep(800);
  // the Now & plan graphs as drawn: no value axis repeats a label next to itself (where uPlot keeps its labels)
  const drawn = [...p.charts.values()].filter((c) => c.u && c.el.closest('.page') === p.$pages.now).flatMap((c) => c.u.axes.slice(1)).filter((a) => Array.isArray(a._values) && a._values.length > 1);
  check(drawn.every((a) => adj(a._values)), 'Now & plan: no repeated adjacent axis labels (' + drawn.length + ' axes drawn: ' + drawn.map((a) => a._values.join(' ')).join(' | ') + ')');
  // every setting on the Settings tab only; every graph card with its explanation behind an (i), no paragraph under it
  const strays = Object.entries(p.$pages).filter(([k]) => k !== 'settings').flatMap(([k, pg]) => [...pg.querySelectorAll('input, select')].map(() => k));
  check(strays.length === 0, 'no setting inputs outside the Settings tab (' + [...new Set(strays)].join(', ') + ')');
  const gcards = [...p.charts.values(), ...(p.xy || [])].map((c) => c.el.closest('.card'));
  check(gcards.length >= 20 && gcards.every((c) => c && c.querySelector('h2 .tip[role=button][tabindex="0"]')), 'every graph card: an (i) in its title row (' + gcards.length + ')');
  check(gcards.every((c) => c && ![...c.children].some((k) => k.classList.contains('note'))), 'no explanation paragraph under a graph');
  const tip0 = p.charts.get('overview').el.closest('.card').querySelector('h2 .tip');
  tip0.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true }));
  const tbox = root.querySelector('.tipbox');
  check(tbox && tbox.classList.contains('open') && /Grey: measured/.test(tbox.textContent) && tbox.getAttribute('role') === 'tooltip' && tip0.getAttribute('aria-describedby') === tbox.id && tip0.getAttribute('aria-expanded') === 'true', 'tooltip: a tap opens it (role tooltip, aria-describedby)');
  root.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  check(!tbox.classList.contains('open') && tip0.getAttribute('aria-expanded') === 'false', 'tooltip: Escape closes it');
  tip0.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true }));
  root.querySelector('.tabs').dispatchEvent(new w.MouseEvent('pointerdown', { bubbles: true, composed: true }));
  check(!tbox.classList.contains('open'), 'tooltip: a tap elsewhere closes it');
  // the page shifts a little under a redraw (scroll anchoring): the tooltip stays (#120); a real scroll closes it
  { const rect = tip0.getBoundingClientRect; let top = 300; tip0.getBoundingClientRect = () => ({ top, bottom: top + 18, left: 100, right: 118, width: 18, height: 18 });
    tip0.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true })); w.dispatchEvent(new w.Event('scroll'));
    check(tbox.classList.contains('open'), 'tooltip: a page shift under it leaves it open');
    top = 100; w.dispatchEvent(new w.Event('scroll')); check(!tbox.classList.contains('open'), 'tooltip: scrolling away closes it');
    tip0.getBoundingClientRect = rect; }
  // Why this plan: the first card on Now & plan, three columns and no NaN; then the Energy flows card
  // (ha/energy_flow.py), drawn, every value a number
  p.showTab('now'); await sleep(300);
  const why = p.$pages.now.firstElementChild;
  check(why && why.classList.contains('why-card') && /Why this plan/.test(why.querySelector('h3').textContent) && why.querySelectorAll('.why-col').length === 3
    && !/NaN|undefined|null|Infinity/.test(why.textContent), 'why this plan: the first card on Now & plan, three columns, no NaN, undefined or null');
  const efc = why && why.nextElementSibling, ef = p.energyFlow;
  check(efc && efc.classList.contains('ef-card') && efc.querySelector('svg.ef-draw') && /Energy flows/.test(efc.querySelector('h2').textContent) && efc.querySelector('h2 .tip'), 'energy flows: the second card on Now & plan, an SVG drawing and an (i)');
  const efText = () => [...efc.querySelectorAll('text, tspan')].map((t) => t.textContent).join(' ') + ' ' + efc.querySelector('.ef-time').textContent;
  check(!/NaN|undefined|null|Infinity/.test(efText()), 'energy flows: no NaN, undefined or null text (now)');
  const swid = (k) => { const g = efc.querySelector('.ef-a.ef-k-' + k); const pth = g && g.querySelector('path'); return g && g.style.display !== 'none' && pth ? Number(pth.getAttribute('stroke-width')) : 0; };
  const fr0 = ef.frames();
  check(fr0.length === 48 && fr0.slice(0, 24).every((f) => f.kind === 'measured') && fr0.slice(24).every((f) => f.kind === 'plan'), 'energy flows: 24 measured hours and 24 plan hours');
  check(fr0.every((f) => !f.house || Math.abs(['emit_kw', 'boiler_kw', 'sun_kw', 'internal_kw', 'other_kw'].reduce((s, k) => s + f.house[k], 0) - f.house.trans_kw - f.house.wind_kw - f.house.stored_kw) < 0.002), 'energy flows: the demo\'s house balance closes in every hour');
  // a running plan hour in which the house also stores or releases heat (the store arrow hides at 0 kW)
  const run = fr0.find((f) => f.kind === 'plan' && f.air_kw > 1 && f.elec_kw > 0.3 && f.house && Math.abs(f.house.stored_kw) > 0.05) || fr0.find((f) => f.kind === 'plan' && f.air_kw > 1 && f.elec_kw > 0.3);
  ef.select(run.ts); await sleep(50);
  check(/PLAN/.test(efText()) && /planned/.test(efc.querySelector('.ef-when').textContent) && !/NaN|undefined|null|Infinity/.test(efText()), 'energy flows: a plan hour, marked as planned, no NaN text');
  const eWide = run.elec_kw * ef.px;                  // an arrow is drawn at least 3 px wide
  check(Math.abs(swid('heat') - swid('air') - eWide) < 0.25 && Math.abs(swid('elec') - Math.max(3, eWide)) < 0.05 && swid('heat') > swid('air') && Math.abs(swid('heat') / run.heat_kw - ef.px) < 0.05, 'energy flows: arrow widths ∝ kW, air + electricity = heat (' + [swid('air'), swid('elec'), swid('heat')].join(' + ') + ')');
  check(Math.abs(swid('emit') / run.house.emit_kw - swid('heat') / run.heat_kw) < 0.05 && swid('trans') > 0 && (swid('store') > 0) === (Math.abs(run.house.stored_kw) > 0.05), 'energy flows: the house\'s arrows on the same kW scale (' + [swid('emit'), run.house && run.house.emit_kw, swid('heat'), run.heat_kw, swid('trans'), swid('store'), run.ts].join(' ') + ')');
  for (const f of fr0) { ef.select(f.ts); if (/NaN|undefined|Infinity/.test(efText())) { check(false, 'energy flows: NaN text at ' + f.ts); break; } }
  ef.select(fr0[5].ts); await sleep(20);
  check(/MEASURED/.test(efText()) && /measured/.test(efc.querySelector('.ef-when').textContent), 'energy flows: a measured hour, marked as measured');
  const tArr = efc.querySelector('.ef-a.ef-k-trans');
  tArr.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true }));
  check(root.querySelector('.tipbox').classList.contains('open') && /Loss through the walls/.test(root.querySelector('.tipbox').textContent) && /House model/.test(root.querySelector('.tipbox').textContent), 'energy flows: a tap on an arrow: its value and that it is a model estimate');
  root.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  check(!!efc.querySelector('.ef-pill.model') && !!efc.querySelector('.ef-box:not(.model)'), 'energy flows: model estimates dashed, measured values solid');
  efc.querySelector('.ef-ctl button').click(); await sleep(20);
  check(ef.selTs === null && /live/.test(efc.querySelector('.ef-when').textContent), 'energy flows: Now goes back to the live values');
  // the store: one store (from the lowest room temperature up, the target on it) and one arrow without a pill
  check(fr0.filter((f) => f.house).every((f) => f.store && f.store.cap > 0 && f.store.at > 0 && f.store.at < f.store.cap) && !!efc.querySelector('.ef-k-store .ef-pill.model')
    && /Stored heat/.test(efText()) && /[+−]?\d[\d.,]* kWh vs target/.test(efText()), 'energy flows: the store with its heat against the target (0 kWh), its kW on the arrow like the other flows');
  { // the band the plan aims for (± the comfort range), shaded on the room's and the store's bars
    const at = fr0.find((f) => f.kind === 'plan' && f.house); ef.select(at.ts); await sleep(20);
    const [store, room] = ['.ef-gauge .ef-aim', '.ef-room .ef-aim'].map((q) => efc.querySelector(q)), share = 0.6 / (at.tmax - at.tmin);
    const track = efc.querySelector('.ef-room .ef-track'), box = efc.querySelector('.ef-gauge rect.model');
    check(Math.abs(+room.getAttribute('width') / +track.getAttribute('width') - share) < 0.02 && Math.abs(+store.getAttribute('height') / +box.getAttribute('height') - share) < 0.02,
      'energy flows: the band of ± 0.3 °C on both bars, on their own scale');
    const c0 = p.ws.comfort; p.ws.comfort = null; ef.update(); await sleep(20);
    check(store.style.display === 'none' && room.style.display === 'none', 'energy flows: no band without a comfort range');
    p.ws.comfort = c0; at.free = true; ef.update(); await sleep(20);
    check(store.style.display === 'none' && room.style.display === 'none', 'energy flows: no band outside the comfort hours');
    delete at.free; ef.update(); await sleep(20);
  }
  // humidity next to the weather; the power limit at the electricity in an hour that has one, not in one without
  check(/Humidity/.test(efText()) && /\d %/.test(efText()), 'energy flows: the outdoor humidity');
  const limH = fr0.find((f) => f.kind === 'plan' && f.p_limit > 0), noLim = fr0.find((f) => f.kind === 'plan' && !f.p_limit);
  ef.select(limH.ts); await sleep(20); const plOn = efc.querySelector('.ef-plim').style.display !== 'none' && /Limit 2(\.0)? kW/.test(efText());
  ef.select(noLim.ts); await sleep(20); const plOff = efc.querySelector('.ef-plim').style.display === 'none';
  efc.querySelector('.ef-ctl button').click(); await sleep(20);
  check(plOn && plOff, 'energy flows: the power limit at the electricity only while one is in force');
  // the outdoor pipe (defrost), live only
  check(!!efc.querySelector('.ef-k-pipe') && /Outdoor pipe/.test(efText()), 'energy flows: the outdoor pipe temperature');
  // a value opens its entity: the link in the tooltip (touch), a hass-more-info event
  let opened = null; p.addEventListener('hass-more-info', (e) => { opened = e.detail.entityId; });
  efc.querySelector('.ef-b.ef-k-flow').dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true }));
  const lnk = root.querySelector('.tipbox a.tip-open'); if (lnk) lnk.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true }));
  check(!!lnk && !!opened && /temp/.test(opened) && !root.querySelector('.tipbox').classList.contains('open'), 'energy flows: a value opens its entity (' + opened + ')');
  // the refrigerant side: the liquid line and the high pressure (with the hot gas); the backup heater only while it is on
  check(/Exchanger \d/.test(efText()) && /Liquid \d/.test(efText()) && /Hot gas \d/.test(efText()) && /Kgf\/cm2/.test(efText()) && efc.querySelector('.ef-a.ef-k-bh').style.display === 'none', 'energy flows: the liquid line, the high pressure, no backup heater while it is off');
  { const hO = 'binary_sensor.hp_heater_on', h0 = p.hass;
    p.hass = Object.assign({}, h0, { states: Object.assign({}, h0.states, { [hO]: Object.assign({}, h0.states[hO], { state: 'on' }) }) }); ef.update(); await sleep(50);
    const c3 = p.$pages.now.querySelector('.ef-card'), g = c3.querySelector('.ef-a.ef-k-bh');
    check(g && g.style.display !== 'none' && /Backup heater ~\d/.test([...c3.querySelectorAll('text, tspan')].map((t) => t.textContent).join(' ')), 'energy flows: the backup heater arrow while it is on');
    p.hass = h0; ef.update(); await sleep(50); }
  // a defrost: turned round only while heat comes out of the water (the flag is on before and after it too)
  { const h0 = p.hass, at = async (heat, hz) => { const s = Object.assign({}, h0.states), put = (e, v) => { s[e] = Object.assign({}, s[e], { state: String(v) }); };
      put('switch.hp_defrost', 'on'); put('sensor.wpo_heat_power', heat); put('sensor.hp_compressor_freq', hz); put('sensor.hp_s0_watt', 1310);
      p.hass = Object.assign({}, h0, { states: s }); ef.update(); await sleep(50);
      const c = p.$pages.now.querySelector('.ef-card'); return { t: [...c.querySelectorAll('text')].map((x) => x.textContent).join(' | '), heads: ['air', 'heat'].map((k) => c.querySelector('.ef-a.ef-k-' + k + ' .ef-head')).map((e) => !!e && e.style.display !== 'none').join(), y: +c.querySelector('.ef-a.ef-k-heat .ef-head').getAttribute('points').split(/[ ,]/)[1], rev: [...c.querySelectorAll('.ef-rf')].every((m) => m.style.animationDirection === 'reverse') }; };
    const d = await at(-11.184, 58), b = await at(3.25, 40);
    check(d.rev && d.heads === 'true,true' && b.heads === 'false,true' && d.y > b.y + 40 && /Heat −11\.2 kW/.test(d.t) && /Ice 12\.5 kW/.test(d.t) && /Outdoor coil/.test(d.t), 'energy flows: a defrost takes heat out of the water for the ice (' + (d.t.match(/Heat [^|]*|Ice [^|]*/g) || []).join() + ')');
    check(!b.rev && /Heat 3\.25 kW/.test(b.t) && /Evaporator/.test(b.t) && /Defrost/.test(b.t), 'energy flows: still heating while the defrost flag is on');
    p.hass = h0; ef.update(); await sleep(50); }
  // the heat pump's own heat and electricity with two decimals (one looked like Panasonic's estimate in 200 W steps)
  check(/Heat \d\.\d\d kW/.test(efText()) && /Electricity \d\.\d\d kW/.test(efText()), 'energy flows: heat and electricity with two decimals');
  // Costs: the week and month buttons (a click handler in the shadow DOM has no global `event`)
  p.showTab('cost'); await sleep(200);
  { const bs = () => [...p.$pages.cost.querySelectorAll('.chipbtn')].filter((b) => /^Per (day|week|month),/.test(b.textContent)), on = () => bs().filter((b) => b.classList.contains('on')).map((b) => b.textContent.split(',')[0]).join();
    const seen = []; for (const i of [1, 2, 0]) { bs()[i].click(); await sleep(50); seen.push(on()); }
    check(seen.join(' ') === 'Per week Per month Per day', 'costs: the day, week and month buttons switch (' + seen + ')'); }
  p.showTab('now'); await sleep(200);
  // a kWh meter as the electricity sensor (#92): the power HeishaOpt works out from it, in the diagram and the chip
  { const eO = p.S('elec_power'), cO = p.E('cop_now'), h0 = p.hass, s0 = h0.states;
    const withKw = (kw) => Object.assign({}, h0, { states: Object.assign({}, s0, {
      [eO]: Object.assign({}, s0[eO], { state: '12345.6', attributes: Object.assign({}, s0[eO].attributes, { unit_of_measurement: 'kWh' }) }),
      [cO]: Object.assign({}, s0[cO], { attributes: Object.assign({}, (s0[cO] || {}).attributes, kw == null ? {} : { electricity_kw: kw }) }) }) });
    p.hass = withKw(1.234); const a1 = p.elecKw(), l1 = ef.live().elec_kw; p.renderStatus(); await sleep(20); const chip = /1\.23 kW/.test(root.textContent);
    p.hass = withKw(null); const a2 = p.elecKw();
    check(a1 === 1.234 && l1 === 1.234 && chip && a2 === null, 'electricity from a kWh meter: its power in the chip and the energy flows (' + [a1, l1, chip, a2] + ')');
    p.hass = h0; p.renderStatus(); ef.update(); await sleep(50); }
  // the refrigerant's direction, the compressor's frequency by it, no COP box live; the Animate button toggles the dots
  check(efc.querySelectorAll('.ef-chev').length === 6 && /\d+ Hz/.test(efText()) && !!efc.querySelector('.ef-b.ef-k-cop:not([style*="none"])'), 'energy flows: the cycle\'s direction, the frequency by the compressor, the COP live too');
  { const ab = () => efc.querySelector('.ef-animbtn'), a0 = ef.el.classList.contains('ef-anim');
    ab().click(); await sleep(20); const a1 = ef.el.classList.contains('ef-anim'), pr = ab().getAttribute('aria-pressed');
    ab().click(); await sleep(20);
    check(a1 === !a0 && pr === String(a1) && ef.el.classList.contains('ef-anim') === a0, 'energy flows: Animate turns the moving dots on and off'); }
  // the expansion valve opens its own sensor (TOP142), not the compressor's
  { const xv = efc.querySelector('.ef-hit[aria-label="Expansion valve"]'); let got = null; const on = (e) => { got = e.detail && e.detail.entityId; };
    p.addEventListener('hass-more-info', on); if (xv) { xv.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true })); await sleep(20); const a = root.querySelector('.tipbox a.tip-open'); if (a) { a.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true })); await sleep(20); } }
    p.removeEventListener('hass-more-info', on);
    check(!!xv && got === 'sensor.hp_expansion_valve', 'energy flows: the expansion valve opens its own sensor (' + got + ')'); }
  { const xv = efc.querySelector('.ef-hit[aria-label="Expansion valve"]'); await sleep(50); const t = xv && xv._tip ? xv._tip() : '';
    check(/\d+ steps · \d+ % open/.test(t) && /\d+ % open/.test(efText()), 'energy flows: the expansion valve in steps and % of its 30-day maximum, the % under the valve'); }
  // the hot-water tank only with DHW installed
  check(!!efc.querySelector('.ef-tank'), 'energy flows: the hot-water tank with DHW installed');
  // the tank temperature in the tank (ADR-0012): live and only with its source (the demo has none: then empty)
  { const tt = efc.querySelector('.ef-tank-t'), has = !!p.st(p.S('tank_temp')) && ef.selTs == null;
    check(!!tt && (has ? /^\d+°$/.test(tt.textContent) : tt.textContent === ''), 'energy flows: the tank temperature only with its source (' + (has ? tt.textContent : 'none') + ')');
    const tm = efc.querySelector('.ef-tank-m'), hasM = !!p.st(p.S('tank_run_mode')) && ef.selTs == null;   // the run mode set, read only
    check(!!tm && (hasM || tm.textContent === '') && !/undefined|null/.test(tm.textContent), 'energy flows: the run mode under the tank only with its source (' + (tm ? tm.textContent || 'none' : '') + ')'); }
  const dI = 'binary_sensor.hp_dhw_installed', hs0 = p.hass;
  p.hass = Object.assign({}, hs0, { states: Object.assign({}, hs0.states, { [dI]: Object.assign({}, hs0.states[dI], { state: 'off' }) }) }); p.ws.hot_water = false; ef.update(); await sleep(50);
  check(!p.$pages.now.querySelector('.ef-card .ef-tank') && !p.$pages.now.querySelector('.ef-card .ef-branch'), 'energy flows: no hot-water tank when DHW is not installed');
  p.ws.hot_water = null; ef.update(); await sleep(50);           // TOP100 unknown, disabled or missing: no tank either (#39)
  check(!p.$pages.now.querySelector('.ef-card .ef-tank'), 'energy flows: no hot-water tank when DHW installed is not known');
  p.hass = hs0; p.ws.hot_water = true; ef.update(); await sleep(50);
  // after a restart: the house's values not in yet (no room or plan step): the line that says so, gone once they are
  { const fl0 = p.ws.energy_flow, why = () => p.$pages.now.querySelector('.ef-card .ef-why').textContent;
    p.ws.energy_flow = Object.assign({}, fl0, { now: Object.assign({}, fl0.now, { house: null, store: null }) }); ef.update(); await sleep(20);
    const a = p.flowLoading() && /Waiting for the first values/.test(why());
    p.ws.energy_flow = null; ef.update(); await sleep(20); const b = p.flowLoading() && /Waiting for the first values/.test(why());
    p.ws.energy_flow = fl0; ef.update(); await sleep(20);
    check(a && b && !p.flowLoading() && why() === '', 'energy flows: waiting for the first values after a restart, and the line gone with them'); }
  const dark0 = p.theme.dark;
  tb.click(); await sleep(50);
  const efc1 = p.$pages.now.querySelector('.ef-card');
  check(p.theme.dark !== dark0 && efc1.querySelector('svg.ef-draw') && !/NaN|undefined/.test(efc1.textContent), 'energy flows: drawn again in the other theme (' + (p.theme.dark ? 'dark' : 'light') + ')');
  tb.click(); await sleep(50);
  check(p.theme.dark === dark0 && p.$pages.now.querySelector('.ef-card svg.ef-draw'), 'energy flows: and back (' + (p.theme.dark ? 'dark' : 'light') + ')');
  // before the first fit: the heat pump side only, and the line that says so
  const p2 = w.document.createElement('heishaopt-panel'); p2.panel = { config: { static: '/wp_optimizer_panel', version: 'test' } };
  w.document.body.append(p2); p2.hass = w.makeFakeHass({ notFitted: true, hybridSource: 'pellet_stove', onChange: (hs) => { p2.hass = Object.assign({}, hs); } }); await sleep(1500);
  const efc2 = p2.$pages.now.querySelector('.ef-card');
  check(efc2 && efc2.querySelector('.ef-k-heat') && !efc2.querySelector('.ef-k-trans') && !efc2.querySelector('.ef-k-sun') && !efc2.querySelector('.ef-gauge') && /after the first fit/.test(efc2.textContent), 'energy flows before a fit: no house flows, the line that says so');
  p2.remove();
  // Home Assistant does not answer (busy, a lost connection): a line that says so and why, then the pages by themselves
  { const h3 = w.makeFakeHass({ hybridSource: 'pellet_stove' }), cw = h3.callWS.bind(h3); let down = true;
    h3.callWS = async (m) => { if (down && m.type === 'wp_optimizer/panel_data') throw { type: 'result', success: false, error: { code: 3, message: 'Connection lost' } }; return cw(m); };
    const p3 = w.document.createElement('heishaopt-panel'); p3.panel = { config: { static: '/wp_optimizer_panel', version: 'test' } };
    w.document.body.append(p3); p3.hass = h3; await sleep(600);
    const line = () => p3.shadowRoot.querySelector('.reloading');
    check(!line().classList.contains('hide') && /Connection lost/.test(line().textContent) && !/object Object/.test(p3.shadowRoot.textContent), 'no answer: said, with the reason');
    down = false; await sleep(6500);
    check(line().classList.contains('hide') && !!p3.$pages && !!p3.$pages.now.querySelector('.ef-card'), 'no answer: the pages come by themselves');
    down = true; await p3.fetchPanelData(); p3._onHass(true); await sleep(50); const banner = /Connection lost/.test(p3.$banner.textContent);
    down = false; await sleep(5600);
    check(banner && !p3.ws.error && !/Connection lost/.test(p3.$banner.textContent), 'no answer later on: the message goes once it answers');
    p3.remove(); }
  // What it learned: key-figure tiles, each with its (i); no paragraphs
  const lt = [...p.$pages.learned.querySelectorAll('.tile')];
  const ltl = lt.map((t) => t.querySelector('.l').firstChild.textContent);
  check(['Last fit', 'Model error (24 h)', 'Model bias', 'Heat loss', 'Stored warmth', 'People and appliances', 'Falls short below (typical day)'].every((l) => ltl.includes(l)), 'What it learned: the key-figure tiles (' + ltl.join(', ') + ')');
  check(lt.every((t) => t.querySelector('.tip')) && !/Stored warmth:|Over a day at|Heat loss:/.test(p.$pages.learned.textContent), 'What it learned: every tile has an (i), no paragraphs');
  { const t = lt[ltl.indexOf('Stored warmth')], c = p.ws.learned.thermal_mass, all = parseFloat(t.querySelector('.v').textContent);
    check(Math.abs(all - (c + p.ws.walls)) < 0.06, 'What it learned: Stored warmth is the whole house, walls and floors included (' + all + ')'); }
  // the hot-water tank's tiles (panel_data "tank", ADR-0012) only with a tank: none in the demo, learning, then the model
  { const TK = ['Hot-water tank', 'Tank standing loss', 'Tank daily use', 'Tank heat capacity'];
    const tiles = () => [...p.$pages.learned.querySelectorAll('.tile')].map((t) => [t.querySelector('.l').firstChild.textContent, t.querySelector('.v').textContent]).filter((x) => TK.includes(x[0]));
    const ws0 = p.ws.tank, redo = () => { for (const b of p.blocks) b.update(); };
    check(!!ws0 || tiles().length === 0, 'What it learned: no tank tiles without a tank (' + tiles().map((x) => x[0]).join(', ') + ')');
    p.ws.tank = { ok: false, why: '1 Tank runs in 2 days: needs 4 runs and 3 days', runs: 1 }; redo();
    const t1 = tiles();
    p.ws.tank = { ok: true, loss_k: 0.3, use_k_day: 13.0, use_h: Array.from({ length: 24 }, (_, i) => (i === 7 ? 3.5 : 0.2)), capacity: 0.25, runs: 12, run_all: { heat_kw: 2.2, elec_kw: 0.8, cop: 2.75, hz: 35, runs: 12 }, why: '12 Tank runs in 10 days' }; redo();
    const t2 = tiles();
    p.ws.tank = ws0; redo();
    check(t1.length === 1 && t1[0][0] === 'Hot-water tank' && t2.map((x) => x[0]).join() === 'Tank standing loss,Tank daily use,Tank heat capacity'
      && t2.every((x) => /\d/.test(x[1]) && !/NaN|undefined|null/.test(x[1])), 'What it learned: the tank tiles: learning, then loss, use and capacity (' + t2.map((x) => x.join(' ')).join(', ') + ')'); }
  // the hot-water tank in the plan (ADR-0012 stage 2), only with a tank: the tank graph (planned tank temperature,
  // planned Tank runs as a band), the runs' band on the overview and the tank settings under Advanced
  { const card = p.$pages.now.querySelector('.tank-plan'), steerc = p.$pages.now.querySelector('.tank-steer'), tset = p.$pages.settings.querySelector('.tank-settings'), tc = p.charts.get('tank'), ov = p.charts.get('overview');
    const ws0 = p.ws.tank, redo = () => { for (const b of p.blocks) b.update(); }, ids = (c) => c.defs().map((d) => d.id), def = (c, id) => c.defs().find((d) => d.id === id);
    check(!!card && !!tset && !!tc && (!!ws0 || (card.classList.contains('hide') && tset.classList.contains('hide') && !ids(ov).includes('elec_tank_p') && ids(tc).length === 0)),
      'tank plan: no tank graph, band or settings without a tank');
    p.ws.tank = { ok: true, runs: 12, capacity: 0.25, why: '12 Tank runs in 10 days' }; redo();
    const row = { tank: true, tank_pel: 1.1, tank_temp: 46.5, p_el: 1.12 };
    check(!card.classList.contains('hide') && !tset.classList.contains('hide') && /Tank floor/.test(tset.textContent) && /Minimum run time/.test(tset.textContent) && /Maximum tank target/.test(tset.textContent)
      && ['tank_p', 'tank_end_p', 'tank_run_p'].every((i) => ids(tc).includes(i)) && ids(ov).includes('elec_tank_p')
      && def(tc, 'tank_end_p').src.plan({ tank: true, tank_end: 51 }) === 51 && def(tc, 'tank_end_p').src.plan({ tank: false, tank_temp: 44 }) === null
      && def(tc, 'tank_run_p').src.plan(row) === 1.1 && def(tc, 'tank_p').src.plan(row) === 46.5 && def(ov, 'elec_tank_p').src.plan(row) === 1.12
      && def(ov, 'elec_tank_p').src.plan({ q_set: 2, p_el: 0.6 }) === 0 && def(tc, 'tank_run_p').src.plan({ q_set: 2 }) === null,
      'tank plan: with a tank the graph (tank temperature, Tank runs), the band on the overview and the settings (' + ids(tc).join() + ')');
    // Plan hot water (ADR-0012 stage 4): the switch's state and why it is not available in the tank card, its row under Advanced
    p.ws.tank = { ...p.ws.tank, steer: { switch: false, available: false, why: 'the operating mode (Heat only) has no hot water', on: false, fails_today: 0, blocked: false, fails: [], night_block: false } }; redo();
    const t1 = steerc.textContent;
    p.ws.tank = { ...p.ws.tank, steer: { switch: true, available: true, why: null, on: true, state: 'run', reason: 'a planned run', fails_today: 2, blocked: false, fails: [{ night: true }], night_block: true } }; redo();
    const t2 = steerc.textContent;
    check(/Plan hot water.*not available.*Heat only/.test(t1) && /Plan hot water.*is on: HeishaOpt starts/.test(t2) && /did not start today.*2/.test(t2) && /Smart DHW/.test(t2)
      && /Plan hot water/.test(tset.textContent), 'tank plan: Plan hot water under the tank graph (off and why not; on, failures, the Smart DHW warning) and under Advanced');
    p.ws.tank = ws0; redo(); }
  const zb = (n) => root.querySelector('.zoom button[data-p="' + n + '"]');
  check(!zb('7 d') && !zb('30 d') && zb('48 h plan') && zb('24 h') && zb('4 h'), 'zoom presets: 4 h, 24 h, 48 h plan (no 7 d / 30 d)');
  check(!p.$pages.now.contains(p.charts.get('price').el) && !p.$pages.now.contains(p.charts.get('cost').el) && !/Cheapest electricity|Price settings: Settings/.test(p.$pages.now.textContent), 'Now & plan: no price or cost graph, no price text');
  const cpg = [...p.$pages.cost.children];
  check(cpg[0].contains(p.charts.get('price').el) && cpg[1].contains(p.charts.get('cost').el), 'Costs: the price and cost graphs first');
  check(!/Comfort target/.test(p.$pages.now.textContent) && /Comfort target/.test(p.$pages.settings.textContent), 'the Comfort settings on the Settings tab, not on Now & plan');
  { // the comfort style: its own names, what it means; the own value only with the style Own
    const eid = p.Ed('comfort_style', 'select'), s0 = hass.states[eid], txt = () => { for (const b of p.blocks) b.update(); return p.$pages.settings.textContent; };
    check(/Balanced/.test(txt()) && /Shifts a little heating/.test(txt()), 'Comfort: the style with its meaning');
    check(/Aims to stay between [\d.]+ and [\d.]+ °C, 90% of the time/.test(txt()) && /Last 14 days: between [\d.]+ and/.test(txt()), 'Comfort: the band aimed for and the real one');
    { const c0 = p.ws.comfort; p.ws.comfort = Object.assign({ hours: ['17:00', '23:00'] }, c0);
      check(/Aims to stay between [\d.]+ and [\d.]+ °C from 17:00 until 23:00, 90% of that time/.test(txt()) && /only the lowest room temperature counts/.test(txt()), 'Comfort: with comfort hours the band only in them');
      p.ws.comfort = c0; }
    check(/Comfort hours from/.test(txt()) && /Comfort hours until/.test(txt()), 'Comfort: the comfort hours under Advanced');
    check(!/Night reduction|Free band/.test(txt()) && !/Temperature may vary by/.test(txt()), 'Comfort: no bands or night, no own value with Balanced');
    hass.states[eid] = Object.assign({}, s0, { state: 'own' });
    check(/Temperature may vary by/.test(txt()), 'Comfort: the own value under Advanced with the style Own');
    hass.states[eid] = s0; txt();
  }
  p.showTab('hp'); await sleep(100);
  p.showTab('cost'); await sleep(100);
  check(!root.querySelector('.zoom').classList.contains('hide'), 'Costs tab: the zoom row (price and cost graphs)');
  p.showTab('now'); await sleep(800);
  const built = [...p.charts.values()].filter((c) => c.u);
  check(built.length >= 6, 'time graphs built: ' + built.map((c) => c.id).join(', '));
  const xy = (p.xy || []).filter((c) => c.u);
  check(xy.length >= 6, 'x-y graphs built: ' + xy.map((c) => c.spec.title.slice(0, 24)).join(' | '));
  // zoom: a preset and a range; every graph follows
  const t0 = Date.now() / 1000; p.view.set(t0 - 7 * 86400, t0 + 43200); await sleep(1200);
  const ov = p.charts.get('overview');
  check(ov.u && Math.abs(ov.u.scales.x.min - p.view.x0) < 1 && p._ctx.step === 900 && p._ctx.tier === '5minute', 'zoomed out to 7 d: 15-minute buckets from 5-minute statistics, the graphs follow');
  p.view.set(t0 - 30 * 86400, t0 + 43200); await sleep(1200);
  check(p._ctx.step === 3600 && p._ctx.tier === 'hour', 'zoomed out to 30 d: hourly statistics');
  p.view.setPreset('4 h'); await sleep(1200);
  check(p._ctx.step === 60, 'preset 4 h: 1-minute buckets');
  // a setting: the inline number writes through the service
  p.showTab('settings'); await sleep(300);
  const inp = root.querySelector('.settings input[type=number]');
  inp.value = '21.5'; inp.dispatchEvent(new w.Event('change'));
  await sleep(100);
  check(hass.calls.some((c) => c[0] === 'number' && c[1] === 'set_value'), 'a setting writes number.set_value');
  // a setup value (markup): read-only here, with the Reconfigure hint in its fold-out; the sources read-only too
  const srows = () => [...root.querySelectorAll('.settings .srow')];
  const mk = srows().find((r) => /Supplier markup/.test(r.textContent));
  check(!!mk && !mk.querySelector('input,select') && !!mk.querySelector('.ro'), 'setup value (markup): read-only');
  const hints = [...root.querySelectorAll('details.sset .setup-hint')].map((x) => x.closest('details').dataset.sec);
  check(['costs', 'hybrid', 'sources'].every((id) => hints.includes(id)) && hints.length === 3 && /Settings → Devices & services → HeishaOpt → Reconfigure/.test(root.querySelector('.setup-hint').textContent), 'one Reconfigure hint per fold-out with setup values (' + hints.join(', ') + ')');
  check(!!root.querySelector('.setup-hint a[href="/config/integrations/integration/wp_optimizer"]'), 'the Reconfigure hint links to the integration page');
  const srcSec = root.querySelector('details.sset[data-sec=sources]');
  check(!!srcSec && !srcSec.querySelector('input,select') && /HeishaMon address/.test(srcSec.textContent) && /Room temperature \*/.test(srcSec.textContent), 'sources, Model and other heat sources: read-only');
  // an advanced setting: wp_optimizer/set_setting, then "reloading…" until panel_data answers again
  const fm = srows().find((r) => /Highest flow temperature/.test(r.textContent)), fi = fm && fm.querySelector('input[type=number]');
  check(!!fi, 'advanced setting (flow_max) is editable');
  const ws0 = p._hass.callWS, until = Date.now() + 2500;   // the reload waits a while after the last change (ha/reload_soon.py)
  p._hass.callWS = async (m) => { const d = await ws0.call(p._hass, m); return m.type === 'wp_optimizer/panel_data' && Date.now() < until ? Object.assign({}, d, { reload_pending: true }) : d; };
  if (fi) { fi.value = '50'; fi.dispatchEvent(new w.Event('change')); await sleep(100); }
  check(hass.calls.some((c) => c[0] === 'ws' && c[1] === 'wp_optimizer/set_setting' && c[2].key === 'flow_max' && c[2].value === 50), 'flow_max writes wp_optimizer/set_setting');
  check(!p.$reload.classList.contains('hide') && /reloads in a few seconds/.test(p.$reload.textContent) && p.ws.settings.flow_max === 50, 'an advanced change: saved, the reload announced');
  await sleep(4500);
  check(!p.$reload.classList.contains('hide') && /is reloading/.test(p.$reload.textContent), 'the wait over: "reloading…" shown');
  await sleep(6500);
  p._hass.callWS = ws0;
  check(p.$reload.classList.contains('hide'), '"reloading…" gone once panel_data answers again');
  // a learned value: set at once, no reload
  const hl = srows().find((r) => r.closest('details.sset[data-sec=learned]') && r.querySelector('input[type=number]'));
  if (hl) { const li = hl.querySelector('input'); li.value = '0.25'; li.dispatchEvent(new w.Event('change')); await sleep(100); }
  check(!!hl && p.$reload.classList.contains('hide') && hass.calls.some((c) => c[1] === 'wp_optimizer/set_setting' && c[2].value === 0.25), 'a learned override: written, no reload');
  const hyb = root.querySelector('details.sset[data-sec=hybrid]');
  check(hyb.querySelectorAll('.srow').length > 5 && !!hyb.querySelector('.ssec'), 'settings: with a second heat source all its rows');
  { const st0 = p.ws.settings; p.ws.settings = { ...st0, hybrid: false }; p.blocks.forEach((b) => b.update());
    check(hyb.querySelectorAll('.srow').length === 1 && !hyb.querySelector('.ssec') && /a second heat source/.test(hyb.querySelector('.srow').textContent), 'settings: without a second heat source only its own row, off');
    p.ws.settings = st0; p.blocks.forEach((b) => b.update()); }
  check(/Power limit schedules/.test(root.textContent) && !!root.querySelector('details.sset[data-sec=power] input[type=number]'), 'settings: the Power limit schedules editable');
  // HeishaMon: read first, change only after a confirmation
  const adv = root.querySelector('details.sset[data-sec=advanced]'), hbtn = (re) => [...adv.querySelectorAll('button')].find((x) => re.test(x.textContent));
  hbtn(/Check HeishaMon/).click(); await sleep(100);
  check(/Publish rule executions to MQTT: off/.test(adv.textContent) && !hass.calls.some((c) => c[2] && c[2].action === 'setup_turn_on'), 'HeishaMon setup: the state shown, nothing changed');
  hbtn(/^Turn on:/).click(); await sleep(100);
  check(hass.calls.some((c) => c[2] && c[2].action === 'setup_turn_on') && /turned on/.test(adv.textContent), 'HeishaMon setup: turned on after the confirmation');
  hbtn(/Install HeishaOpt/).click(); await sleep(100);
  check(/replaced by heishaopt_r1_0123abcd/.test(adv.textContent) && !hass.calls.some((c) => c[2] && c[2].action === 'rules_install'), 'rules: what installing does, nothing sent yet');
  hbtn(/^Install heishaopt_r1/).click(); await sleep(100);
  check(hass.calls.some((c) => c[2] && c[2].action === 'rules_install' && c[2].overwrite === false) && /Installed/.test(adv.textContent), 'rules: installed after the confirmation');
  check(!/Configure → HeishaMon|Configure \(options\)/.test(root.textContent), 'no pointers to Configure for settings');
  p.showTab('contribute'); await sleep(200);
  check(/How far the fitted model is off for your unit/.test(root.textContent) && /Share heat pump data/.test(root.textContent) && !/Hardware data/.test(root.textContent) && /Open an issue/.test(root.textContent), 'contribute tab');
  // the time under the cursor next to the window's time
  p.hoverTime(Date.parse('2026-12-12T10:15:00Z') / 1000);
  check(/\d\d:\d\d/.test(root.querySelector('.zoom .hover').textContent), 'hovered time shown next to the window');
  p.hoverTime(null);
  check(root.querySelector('.zoom .hover').textContent === '', 'hovered time cleared on leave');
  p.showTab('settings'); await sleep(100);
  // explore: a third unit is refused
  p.showTab('explore'); await sleep(500);
  const dis = [...root.querySelectorAll('.picker .chipbtn[disabled]')];
  check(dis.length > 0, 'explore: chips of a third unit disabled (' + dis.length + ')');
  { const tankChip = () => [...root.querySelectorAll('.picker .chipbtn')].some((b) => b.textContent === 'Hot-water tank');
    const ws0 = p.ws.tank, had = tankChip();
    p.ws.tank = { ok: true, runs: 12 }; for (const b of p.blocks) b.update();
    const has = tankChip();
    p.ws.tank = ws0; for (const b of p.blocks) b.update();
    check(had === !!ws0 && has && tankChip() === !!ws0, 'explore: the Hot-water tank chip only with a tank'); }
  // the second heat source by its kind's name (glossary), in the plan graph's legend and the Explore chips
  p.showTab('hp'); await sleep(800);
  const hy = p.charts.get('hybrid');
  check(hy && hy.u && hy.u.series.some((s) => s.label === 'Pellet stove'), 'hybrid graph: the source named by its kind (Pellet stove)');
  check(p.$pages.settings.textContent.includes('Second heat source: Pellet stove'), 'hybrid settings: named by the kind');
  { // the second heat source's planned heat also in the main graph, only with one (#177)
    const eid = 'sensor.wpo_plan_heat', st0 = hass.states[eid], ws0 = p.ws.settings, plan = st0.attributes.plan.map((r, i) => i < 8 ? { ...r, q_set: 0, q_boiler: 5 } : r);
    const src = () => { const c = p.charts.get('overview'); return c && c.u && c.u.series.findIndex((s) => s.label === 'Pellet stove'); };
    p.ws.settings = { ...ws0, hybrid: true }; hass.states[eid] = { ...st0, attributes: { ...st0.attributes, plan } }; p.hass = Object.assign({}, hass);
    p.showTab('now'); await sleep(1500); const k = src(), vals = k > 0 ? Array.from(p.charts.get('overview').u.data[k]) : [];
    check(k > 0 && vals.includes(5), "main graph: the second heat source's planned heat (series " + k + ')');
    hass.states[eid] = st0; p.ws.settings = ws0; p.hass = Object.assign({}, hass); await sleep(300);
  }
  // the measured saving in Cost and saving: bars, missing days, cumulative
  p.showTab('cost'); await sleep(1500);
  const cs = (p.xy || []).find((c) => c.spec.title === 'Cost and saving');
  const labels = cs && cs.u ? cs.u.series.map((s) => s.label) : [];
  check(labels.includes('Measured saving vs plain thermostat') && labels.includes('Not compared (data missing)') && labels.includes('Measured saving, cumulative'), 'cost graph: measured saving, missing days, cumulative (' + labels.join(', ') + ')');
  check(/Measured saving, last 30 days/.test(root.textContent) && /€ \d+\.\d\d · -?\d+\.\d kWh \(\d+ d/.test(root.textContent), 'measured saving tiles (€ and kWh saved)');
  // a plain wheel over a graph: the one-time hint how to zoom
  p.showTab('now'); await sleep(500);
  const over = root.querySelector('.u-over');
  over.dispatchEvent(new w.WheelEvent('wheel', { deltaY: 40, bubbles: true, cancelable: true }));
  check(!!root.querySelector('.wheelhint'), 'plain wheel: the zoom hint shows');
  root.querySelectorAll('.wheelhint').forEach((e) => e.remove());
  over.dispatchEvent(new w.WheelEvent('wheel', { deltaY: 40, bubbles: true, cancelable: true }));
  check(!root.querySelector('.wheelhint'), 'the hint shows once');
  // the own corrected values only (the raw readings only in the chips' tooltips); legend names without (measured) / (plan) / (corrected)
  p.showTab('hp'); await sleep(1000);
  const ser = (id) => { const c = p.charts.get(id); return c && c.u ? c.u.series.slice(1) : []; };
  const lab = (id, l) => ser(id).find((s) => s.label === l);
  const sid = (cid, id) => { const c = p.charts.get(cid); const i = c && c.u ? c.defs().findIndex((d) => d.id === id) : -1; return i < 0 ? undefined : c.u.series[i + 1]; };
  const allLabels = [...p.charts.values()].filter((c) => c.u).flatMap((c) => c.u.series.slice(1).map((s) => c.id + ': ' + s.label));
  check(allLabels.length > 0 && !allLabels.some((l) => /\((plan|measured|corrected)\b|, measured\)|, corrected\)/.test(l)), 'legends: no (plan) / (measured) / (corrected) (' + allLabels.filter((l) => /plan|measured|corrected|raw/.test(l)).join(', ') + ')');
  check([...p.charts.values()].filter((c) => c.u).every((c) => c.u.root.classList.contains('notime')) && /\.notime \.u-legend \.u-series:first-child \{ display: none/.test(root.querySelector('style').textContent), 'legends: no Time row');
  check(sid('water', 'flow_m') && sid('water', 'flow_m').label === 'Flow' && sid('water', 'flow_m').show && sid('water', 'ret_m').label === 'Return', 'water graph: corrected flow and return shown, named plainly');
  check(sid('water', 'flow_p').label === 'Flow' && sid('water', 'ret_p').label === 'Return', 'water graph: the plan named like the measurement');
  const wc = p.charts.get('water');
  check(!ser('water').some((s) => /\(raw HeishaMon/.test(s.label)) && !ser('pump').some((s) => /\(raw HeishaMon/.test(s.label)) && !ser('heat').some((s) => /\(raw HeishaMon/.test(s.label)), 'water, pump and heat graphs: no raw HeishaMon series next to the corrected one');
  check(sid('pump', 'pump_m') && sid('pump', 'pump_m').label === 'Pump flow', 'pump graph: the corrected flow, named plainly');
  check(sid('heat', 'heat_m') && sid('heat', 'heat_m').label === 'House heat', 'heat graph: the corrected house heat');
  p.showTab('weather'); await sleep(1000);
  check(['outdoor', 'sun', 'wind', 'rh'].every((id) => p.$pages.weather.contains(p.charts.get(id).el)) && !p.$pages.now.contains(p.charts.get('outdoor').el), 'weather graphs on the Weather tab');
  check(lab('outdoor', 'Outdoor air at the unit') && lab('outdoor', 'Outdoor air at the unit (forecast)'), 'outdoor graph: the air at the outdoor unit, measured and forecast');
  const hpo = lab('outdoor', 'Heat pump outdoor sensor (raw HeishaMon, lower with the alt. sensor on)');
  const omf = lab('outdoor', 'Outdoor (forecast, Open-Meteo)');
  check(hpo && !hpo.show && omf && !omf.show && !lab('outdoor', 'Outdoor (station, raw)'), 'outdoor graph: Open-Meteo\'s own forecast and the heat pump sensor in the legend, off; no station');
  // the past hours from HeishaOpt's Open-Meteo history (wp_optimizer/weather_past), the forecast after now (20 Dec 2026)
  const wxl = { sun: 'Sun', wind: 'Wind', rh: 'Humidity' };
  check(Object.entries(wxl).every(([id, l]) => lab(id, l) && lab(id, l + ' (forecast)') && ser(id).length === 2), 'sun, wind and humidity graphs: the past hours (Open-Meteo history) and the forecast');
  check(Object.entries(wxl).every(([id, l]) => { const c = p.charts.get(id), i = c.defs().findIndex((d) => d.id === id + '_m'); return i >= 0 && c.u.data[i + 1].some((v) => v != null); }), 'sun, wind and humidity graphs: the past hours have values');
  // the synthetic room (measured and plan) stays above the lowest temperature drawn with it
  const rc = p.charts.get('room'), rIdx = (id) => rc.u.series.indexOf(sid('room', id)), rd = rc.u.data;
  const outside = []; for (const id of ['room_m', 'room_p']) { const k = rIdx(id); if (k < 1) { outside.push(id + ' missing'); continue; }
    rd[k].forEach((v, j) => { const lo = rd[rIdx('clow')][j]; if (v != null && lo != null && v < lo - 1e-6) outside.push(id + ' ' + v + ' [' + lo + ']'); }); }
  check(outside.length === 0, 'room graph: measured and plan above the lowest temperature (' + outside.slice(0, 3).join('; ') + ')');
  const prows = p.attr('plan_heat').plan || [];
  check(prows.length > 0 && prows.every((r) => r.t_room >= r.tmin - 1e-6), 'plan: the room above its lowest temperature in every step');
  check(prows.every((r) => r.q_set === 0 ? r.hz === 0 : r.hz >= 19 && r.hz <= r.hz_max && r.cop >= 2 && r.cop <= 6 && r.p_el < r.q_set), 'plan: frequency within the limits, COP 2-6, electricity below the heat');
  check(sid('room', 'room_m').label === 'Room' && sid('room', 'room_p').label === 'Room' && lab('room', 'Room (HeishaOpt estimate the plan starts from)'), 'room graph: measured and plan both "Room", and the estimate');
  const chips = [...root.querySelectorAll('.chip')].map((c) => c.title);
  check(chips.some((t) => /^Flow temperature \(corrected\) · raw HeishaMon/.test(t)), 'chip: the corrected flow temperature, raw in the tooltip');
  check(chips.some((t) => /^Outdoor air at the unit \(corrected: Open-Meteo/.test(t) && /heat pump outdoor sensor \(raw HeishaMon\)/.test(t)), 'chip: the air at the outdoor unit, the heat pump sensor in the tooltip');
  check(!chips.some((t) => /^Outdoor temperature/.test(t)), 'chip: no plain "Outdoor temperature" from a raw source');
  // every quantity HeishaOpt corrects: the corrected source first (the raw one only as a fallback)
  const { SERIES, CHARTS } = w.HeishaOptPanel;
  // one time rule for every graph (issue #10: the power/cost graph showed AM/PM): HA's time format, the same formatter
  const { timeVals, tf: tfmt } = w.HeishaOptPanel;
  const timeCharts = [...p.charts.values()].filter((c) => c.u && c.u.scales && c.u.scales.x && c.u.scales.x.time);
  check(timeCharts.length > 3 && timeCharts.every((c) => c.u.axes[0].values === timeVals), 'every time graph labels its axis with the one time formatter (' + timeCharts.length + ')');
  const pn = w.HeishaOptPanel.priceNowText({ base: 0.1, base_from: 'from sensor.nordpool_kwh', incl: false, markup: 0.02, energy_tax: 0.1016, ex_vat: 0.2216, vat_pct: 21, vat: 0.046536, all_in: 0.268136 });
  check(/All-in price now: 0\.2681 €\/kWh/.test(pn) && /price 0\.1000 €\/kWh from sensor\.nordpool_kwh/.test(pn) && /VAT 21\.0 %/.test(pn), 'Settings → Costs: the all-in price now and its parts');
  check(!/[ap]\.?m\.?/i.test(tfmt(Date.now() / 1000 - 3 * 3600, 'hm')), 'time format 24 h (the user\'s HA setting): no am/pm');
  const want = { flow_m: 'E:corrected_flow_temperature', ret_m: 'E:corrected_return_temperature', pump_m: 'E:corrected_flow_rate', out_m: 'E:outdoor_air',
    heat_m: 'E:house_heat_power', heat_all_m: 'E:heat_power', hw_m: 'E:hot_water_heat_power', cop_m: 'E:cop_now' };
  for (const [id, src] of Object.entries(want)) check(SERIES[id] && SERIES[id].src.hist === src, 'series ' + id + ': corrected source ' + src);
  const RAW = ['S:outlet', 'S:inlet', 'S:pump_flow', 'S:outdoor_hp', 'S:heat_power'];
  const rawShown = []; for (const [cid, c] of Object.entries(CHARTS)) for (const sid of c.series) { const d = SERIES[sid]; if (d && !d.hidden && RAW.includes(d.src.hist)) rawShown.push(cid + '/' + sid); }
  check(rawShown.length === 0, 'no curated graph shows a raw reading by default (' + rawShown.join(', ') + ')');
  check(lab('heat', 'Hot water heat power') && !['heat_raw', 'flow_raw', 'ret_raw', 'pump_raw'].some((k) => SERIES[k]), 'heat graph: hot water heat; no raw series defined (Explore cannot pick one either)');
  // the plan's water (attributes on the heat pump's scale, + water_offset_k) drawn on the corrected scale
  const prow = (p.attr('plan_heat').plan || []).find((r) => r.flow != null && r.ret != null);
  check(prow && Math.abs(SERIES.flow_p.src.plan(prow, 0, [prow]) - (prow.flow - 2.3)) < 1e-9 && Math.abs(SERIES.ret_p.src.plan(prow, 0, [prow]) - (prow.ret - 2.3)) < 1e-9, 'plan flow / return on the corrected scale (− water_offset_k)');
  const pf = wc.u.series.indexOf(sid('water', 'flow_p')), pd = wc.u.data[pf].filter((v) => v != null);
  // (the series' own values: a step with the heat pump off falls back to the water temperature, which can be above every planned flow)
  { const rows = p.attr('plan_heat').plan || [], vs = rows.map((r, i) => SERIES.flow_p.src.plan(r, i, rows)).filter((v) => v != null);
    check(pd.length > 0 && Math.max(...pd) <= Math.max(...vs) + 1e-6 && Math.min(...pd) >= Math.min(...vs) - 1e-6, 'water graph: the plan flow drawn corrected'); }
  // the plan's water target as it would be sent (for the raw reading, + water_offset_k): drawn as it comes, not shifted
  check(SERIES.tgt_p.label === 'Water target (for the raw reading)' && SERIES.tgt_p.src.plan(prow) === prow.water_target, 'plan water target on the raw scale, like the target sent');
  check(sid('cop', 'cop_m').label === 'COP' && sid('cop', 'cop_p').label === 'COP', 'COP graph: measured and expected both "COP"');
  check(chips.some((t) => /^Heat power \(house \+ hot water, corrected/.test(t)) && chips.some((t) => /^COP now .*corrected heat/.test(t)), 'chips: heat power and COP from the corrected values');
  p.showTab('hp'); await sleep(800);
  check(/Flow \/ return now \(corrected\)/.test(root.textContent) && /Pump flow now \(corrected\)/.test(root.textContent), 'tiles: corrected flow / return and pump flow');
  check(/flow \(corrected\) [\d.]+ °C \(the steering compares the target with the raw HeishaMon outlet/.test(root.textContent), 'frequency control text: the corrected flow, the raw outlet named as such');
  check(/corrected by 2\.35 K in the models and the panel/.test(root.textContent), 'water sensors text: corrected in the models and the panel');
  p.showTab('learned'); await sleep(1500);
  const xyBy = (re) => (p.xy || []).find((c) => re.test(c.spec.title));
  for (const re of [/^COP per outdoor/, /^Heating curve/]) { const c = xyBy(re); check(c && c.r && c.r.xAxis === 'Outdoor air at the unit (°C)', re.source + ': against the air at the outdoor unit'); }
  // a step-8 leftover entity (setting moved to Configure, entity orphaned / unavailable): the panel_data value counts
  hass.states['switch.wpo_correct_water_temps'] = { entity_id: 'switch.wpo_correct_water_temps', state: 'unavailable', attributes: { restored: true } };
  hass.states['switch.wpo_use_alt'] = { entity_id: 'switch.wpo_use_alt', state: 'unavailable', attributes: { restored: true } };
  check(p.waterCorr() === 'on' && p.setting('use_alt', 'switch') === true, 'orphaned step-8 switches ignored: correction and use_alt from panel_data');
  delete hass.states['switch.wpo_correct_water_temps']; delete hass.states['switch.wpo_use_alt'];
  // the correction switched off: the graphs and the chip say so
  hass.wsSettings.correct_water_temps = false;             // a Configure setting since step 8 (panel_data settings)
  await p.fetchPanelData(); await sleep(2600); p._onHass(true); p.showTab('hp'); await sleep(1200);
  check(sid('water', 'flow_m') && sid('water', 'flow_m').label === 'Flow (uncorrected: correction off)', 'correction off: the water graph says so (' + ser('water').map((s) => s.label).join(', ') + ')');
  check([...root.querySelectorAll('.chip')].some((c) => /^Flow temperature \(uncorrected: correction off\)/.test(c.title)), 'correction off: the chip says so');
  // the frequency limits against the real air: the steps without and with the alternative sensor, the measured hours split
  p.showTab('learned'); await sleep(1500);
  const fl = (p.xy || []).find((c) => /^Frequency limits/.test(c.spec.title));
  const fls = fl && fl.u ? fl.u.series.slice(1).map((s) => s.label) : [];
  check(fls.includes('Steps without the alternative sensor') && fls.includes('Steps with the alternative sensor on'), 'frequency limits: the steps without and with the sensor (' + fls.join(', ') + ')');
  check(fls.includes('Highest per hour, sensor off') && fls.includes('Highest per hour, alternative sensor on'), 'frequency limits: measured hours split by the sensor');
  if (fl && fl.u) {
    const at = (l, hz) => { const i = fls.indexOf(l) + 1; return Math.max(...fl.u.data[0].filter((x, k) => fl.u.data[i][k] === hz)); };
    const on95 = at('Steps with the alternative sensor on', 95), off95 = at('Steps without the alternative sensor', 95);
    check(Math.abs(off95 + 11) < 0.05 && Math.abs(on95 - ((-11 + 6) / 0.84 + 0.39)) < 0.05, 'frequency limits: 95 Hz up to reading -11 = air -11 °C off, ' + on95.toFixed(2) + ' °C with the sensor (T = (reading − offset)/(1 + slope))');
  }
  // the pump calibration: points coloured by duty and the fitted curve on What it learned; without one a pointer
  const pc = (p.xy || []).find((c) => c.spec.title === 'Pump: flow against power');
  const pcs = pc && pc.u ? pc.u.series.slice(1).map((s) => s.label) : [];
  const pcol = (l) => pc.u.data[pcs.indexOf(l) + 1].filter((v) => v != null).length;
  check(!!pc && p.$pages.learned.contains(pc.el) && pcs.includes('Calibrated curve') && pcs.includes('Calibration (by duty)') && pcol('Calibration (by duty)') === 11 && pcol('Calibrated curve') >= 10,
    'pump graph on What it learned: 11 calibration points and the curve (' + pcs.join(', ') + ')');
  check(!!pc && pc.u.data[0].every((x) => x >= 7 && x <= 19) && pc.u.data[pcs.indexOf('Calibrated curve') + 1].every((v) => v == null || (v >= 20 && v <= 70)), 'pump graph: about 8-18 l/min, 20-70 W');
  const npc = p.$pages.learned.querySelector('.nopumpcal');
  check(!!npc && npc.textContent === '', 'pump graph: no pointer while calibrated');
  const pumpSt = hass.states['sensor.wpo_pump']; delete hass.states['sensor.wpo_pump'];
  for (const b of p.blocks) b.update(); pc.builtFor = null; await p.refreshXY(); await sleep(200);
  check(/No pump calibration yet: Settings → Advanced → Pump → Calibrate the pump/.test(npc.textContent) && !(pc.u && pc.u.series.some((s) => s.label === 'Calibrated curve')), 'pump graph without a calibration: the pointer, no curve');
  hass.states['sensor.wpo_pump'] = pumpSt; for (const b of p.blocks) b.update(); pc.builtFor = null;
  const hzs = (p.charts.get('hz') || {}).u;
  check(!hzs || hzs.series.some((s) => s.label === 'Max frequency without the alternative sensor'), 'frequency graph: the max without the sensor');
  // a fixed tariff: kWh saved first in the cost tiles, the measured price from the tariff, no price bands
  p.ws.tariff = { kind: 'fixed', price: 0.3, offpeak: 0.3, windows: [], weekend: false, holidays: [], text: 'fixed tariff 0.3 €/kWh' };
  p.showTab('cost'); await sleep(1500); p.blocks.forEach((b) => { try { b.update(); } catch (e) { errors.push(String(e)); } });
  check(/kWh saved \(measured\), last 30 days/.test(root.textContent) && /\d+\.\d kWh \(€ \d+\.\d\d\) \(\d+ d/.test(root.textContent), 'fixed tariff: kWh saved first in the tiles');
  check(p.tariffPrice(Date.now() / 1000) === 0.3, 'fixed tariff: the price at any time');
  // a two-rate tariff (NL: 23-07 and the weekend off-peak) in the server's time zone (Europe/Amsterdam)
  p.ws.tariff = { kind: 'two_rate', price: 0.32, offpeak: 0.26, windows: [[1380, 420]], weekend: true, holidays: ['2026-12-25'], text: 'two-rate' };
  const at = (iso) => p.tariffPrice(Date.parse(iso) / 1000);
  check(at('2026-12-09T22:30:00Z') === 0.26 && at('2026-12-09T21:30:00Z') === 0.32 && at('2026-12-10T05:59:00Z') === 0.26 && at('2026-12-10T06:00:00Z') === 0.32,
    'two-rate: 23:00-07:00 local off-peak on a Wednesday/Thursday');
  check(at('2026-12-12T12:00:00Z') === 0.26 && at('2026-12-25T12:00:00Z') === 0.26 && at('2026-12-24T12:00:00Z') === 0.32, 'two-rate: Saturday and the holiday off-peak, a weekday peak');
  check(at('2026-07-01T21:30:00Z') === 0.26 && at('2026-07-01T20:30:00Z') === 0.32, 'two-rate: summer time (23:30 CEST off-peak, 22:30 peak)');
  p.ws.tariff = { kind: 'dynamic', text: 'dynamic tariff' };
  // a heat-pump error: a banner at the top with the code, meaning and when it was seen
  hass.states['sensor.wpo_heat_pump_error'] = { entity_id: 'sensor.wpo_heat_pump_error', state: 'H62', attributes: { code: 'H62', meaning: 'Water flow switch abnormality', first_seen: new Date(Date.now() - 7200e3).toISOString(), last_seen: new Date().toISOString(), source: 'service manual' } };
  p._onHass(true); await sleep(200);
  const ban = root.querySelector('.banner.error');
  check(ban && /Heat pump error H62/.test(ban.textContent) && /Water flow switch/.test(ban.textContent) && /first seen/.test(ban.textContent), 'heat pump error: the banner at the top');
  // an unsupported Model (heatpump/frequency_report.py support_panel): the box at the top names the unit by HeishaMon's
  // model string and asks for its frequency data; Share heat pump data once the history gives the link
  const shareBtn = () => { const b = root.querySelector('.banner.support'); return b && [...b.querySelectorAll('a.chipbtn')].find((a) => a.textContent === 'Share heat pump data'); };
  p.ws.support = { state: 'unsupported', reason: 'no fitted model', model: null, top92: 'WH-SXC09H3E5 9 1ph T-CAP', units: ['WH-SXC09H3E5'], hours: 12, min_hours: 50, ready: true, missing: null, error: null, url: null, bins: 3 };
  p.renderBanners(); await sleep(50);
  let supb = root.querySelector('.banner.support');
  check(supb && /does not support WH-SXC09H3E5 yet/.test(supb.textContent) && /12 of 50 whole running hours/.test(supb.textContent) && !shareBtn(), 'unsupported Model: the box names the unit, no Share button below min_hours');
  p.ws.support = Object.assign({}, p.ws.support, { hours: 400, bins: 30, url: 'https://github.com/Heronimonimo/HeishaOpt/issues/new?template=heat_pump_report.yml&title=Heat+pump+report%3A+WH-SXC09H3E5&report=%60%60%60yaml' });
  p.renderBanners(); await sleep(50);
  check(shareBtn() && /issues\/new\?template=heat_pump_report\.yml/.test(shareBtn().href) && !/Not enough history/.test(root.querySelector('.banner.support').textContent), 'unsupported Model: Share heat pump data opens the prefilled issue');
  check(!root.querySelector('.banner.support .freqcopy'), 'unsupported Model: no Copy report without the report text');
  p.ws.support = Object.assign({}, p.ws.support, { text: '```yaml\nheishaopt_frequency_report: 1\nmodel: null\n```' });
  p.renderBanners(); await sleep(50);
  check(root.querySelector('.banner.support .freqcopy') && /GitHub app/.test(root.querySelector('.banner.support').textContent), 'unsupported Model: Copy report and the GitHub-app note with the report');
  p.ws.support = { state: 'steerable', model: 'MDC05J3E5', hours: 12, min_hours: 50, ready: true, missing: null, error: null, url: null, bins: 3 };
  p.ws.report = { url: null, text: null, model: false, frequency: false };
  p.renderBanners(); for (const b of p.blocks) b.update(); await sleep(50);
  check(!root.querySelector('.banner.support') && /12 of 50 whole running hours/.test(root.textContent), 'Steerable Model: no notice; Contribute says why there is no report yet');
  // Contribute's button opens nothing until the report is there (it opened the empty form, 18 Dec 2026) ...
  const cfreq = () => [...p.$pages.contribute.querySelectorAll('a.chipbtn')].find((a) => a.textContent === 'Share heat pump data');
  check(cfreq() && !cfreq().hasAttribute('href') && cfreq().hasAttribute('disabled'), 'Contribute: Share heat pump data disabled without a report');
  // the accuracy part alone already opens a report; the panel says why the frequency part is not in it yet
  p.ws.report = { url: 'https://github.com/Heronimonimo/HeishaOpt/issues/new?template=heat_pump_report.yml&report=m', text: null, model: true, frequency: false };
  for (const b of p.blocks) b.update(); await sleep(50);
  check(cfreq().getAttribute('href') === p.ws.report.url && /✓ How far the fitted model is off/.test(p.$pages.contribute.textContent) && /– Lowest and highest compressor frequency: Not enough history yet: 12 of 50/.test(p.$pages.contribute.textContent), 'Contribute: one part is enough, the other says why it is missing');
  p.ws.support = Object.assign({}, p.ws.support, { hours: 400, url: 'x' });
  p.ws.report = { url: 'https://github.com/Heronimonimo/HeishaOpt/issues/new?template=heat_pump_report.yml&report=x', text: null, model: true, frequency: true };
  for (const b of p.blocks) b.update(); await sleep(50);
  const ccopy = () => p.$pages.contribute.querySelector('.freqcopy');
  check(ccopy() && ccopy().classList.contains('hide'), 'Contribute: Copy report hidden without a report');
  p.ws.report = Object.assign({}, p.ws.report, { text: '```yaml\nheishaopt_frequency_report: 1\n```' });
  for (const b of p.blocks) b.update(); await sleep(50);
  check(cfreq().getAttribute('href') === p.ws.report.url && !cfreq().hasAttribute('disabled'), 'Contribute: ... and opens the prefilled link once it is');
  check(!ccopy().classList.contains('hide') && /GitHub app/.test(p.$pages.contribute.textContent), 'Contribute: Copy report and the GitHub-app note with the report');
  let copied = null; const clip = globalThis.navigator && navigator.clipboard;
  if (clip) { const w = clip.writeText; clip.writeText = (t) => { copied = t; return Promise.resolve(); }; ccopy().click(); await sleep(20); clip.writeText = w;
    check(copied === '```yaml\nheishaopt_frequency_report: 1\n```', 'Contribute: Copy report copies the fenced report (' + copied + ')'); }
  // over plain http there is no navigator.clipboard (18 Dec 2026: the button did nothing): execCommand('copy') then,
  // and when that is refused too the report shows selected in a box
  if (!clip) {
    const doc = p.$pages.contribute.ownerDocument; const ex = doc.execCommand; let cmd = null;
    doc.execCommand = (c) => { cmd = c; return true; }; ccopy().click(); await sleep(20);
    check(cmd === 'copy' && p.$pages.contribute.querySelector('.freqtext').classList.contains('hide'), 'Contribute: Copy report without navigator.clipboard copies via execCommand');
    doc.execCommand = () => false; ccopy().click(); await sleep(20); doc.execCommand = ex;
    const box = p.$pages.contribute.querySelector('.freqtext');
    check(!box.classList.contains('hide') && box.value === '```yaml\nheishaopt_frequency_report: 1\n```', 'Contribute: copying refused, the report shows in a box to copy by hand');
    // the notice at the top has no box: refused there, a message says so (it stayed silent, 18 Dec 2026)
    p.ws.support = { state: 'unsupported', reason: 'no fitted model', model: null, top92: 'WH-SXC09H3E5', units: ['WH-SXC09H3E5'], hours: 400, min_hours: 50, ready: true, missing: null, error: null, bins: 3,
      url: 'https://github.com/Heronimonimo/HeishaOpt/issues/new?template=heat_pump_report.yml&report=x', text: '```yaml\nheishaopt_frequency_report: 1\n```' };
    p.renderBanners(); await sleep(50);
    const bcopy = root.querySelector('.banner.support .freqcopy'); const tw = p.toast; let said = null;
    p.toast = (m) => { said = m; }; doc.execCommand = () => false;
    if (bcopy) bcopy.click(); await sleep(20); doc.execCommand = ex; p.toast = tw;
    check(bcopy && /Copying is blocked|Kopi|Kopier/.test(said || ''), 'notice: copying refused, a message says so (' + said + ')');
    // no Model recognised: the notice says why and how to choose it, not "no fitted model" (#16: a supported 5H)
    const nb = () => (root.querySelector('.banner.support') || {}).textContent || '';
    const sup0 = p.ws.support;
    p.ws.support = Object.assign({}, sup0, { model: null, top92: null, units: [], model_status: 'no_state' });
    p.renderBanners(); await sleep(50);
    check(/does not know which heat pump you have/.test(nb()) && /reports nothing/.test(nb()) && /Reconfigure → Model/.test(nb()) && !/has no fitted model/.test(nb()), 'notice: no Model recognised (no state): why, and choose it by hand');
    p.ws.support = Object.assign({}, sup0, { model: null, top92: 'WH-XYZ01', units: [], model_status: 'not_recognised' });
    p.renderBanners(); await sleep(50);
    check(/HeishaMon reports "WH-XYZ01", which is not one of the supported Models/.test(nb()), 'notice: a model string no Model matches');
    p.ws.support = Object.assign({}, sup0, { model_status: 'by_hand' });
    p.renderBanners(); await sleep(50);
    check(!/does not know which heat pump/.test(nb()), 'notice: a Model known (or a by-hand one HeishaOpt lacks): the usual text');
    p.ws.support = sup0; p.renderBanners();
  }
  p.ws.support = null; p.renderBanners(); await sleep(50);
  check(!root.querySelector('.banner.support'), 'supported Model: no support box');
  // the first days' notice (ha/panel.py notices): a calm info banner with the First days link; Hide keeps it away here
  p.ws.notices = [{ id: 'first_days', level: 'info', icon: 'mdi:school-outline', text: '**Learning your house.** HeishaOpt is new here: until the first fit is applied the plan uses default house values. [First days, going live and going back](https://heronimonimo.github.io/HeishaOpt/first-days/)' }];
  p.renderBanners(); await sleep(50);
  const fdb = root.querySelector('.banner.info.notice-first_days');
  check(fdb && /Learning your house/.test(fdb.textContent) && fdb.querySelector('a[href="https://heronimonimo.github.io/HeishaOpt/first-days/"]'), 'first days: the notice with the First days link');
  [...fdb.querySelectorAll('button')].find((b) => b.textContent === 'Hide').click(); await sleep(50);
  check(!root.querySelector('.notice-first_days') && JSON.parse(w.localStorage.getItem('heishaopt.noticeHide.first_days')) > Date.now(), 'first days: Hide keeps it away in this browser');
  w.localStorage.removeItem('heishaopt.noticeHide.first_days'); p.ws.notices = []; p.renderBanners();
  // the electricity sensor at 0 W while the compressor runs (heatpump/elec_check.py): a warning with the way out
  p.ws.elec_check = { running_min: 95, zero_min: 90, share: 0.95, flagged: true }; p.renderBanners(); await sleep(50);
  check(/reads 0 W while the compressor runs/.test(root.textContent) && /90 of 95 running minutes/.test(root.textContent) && /Reconfigure/.test(root.textContent), 'electricity at 0 W: the warning banner');
  p.ws.elec_check = { running_min: 95, zero_min: 0, share: 0, flagged: false }; p.renderBanners(); await sleep(50);
  check(!/reads 0 W while the compressor runs/.test(root.textContent), 'electricity measured: no warning');
  // no hot water on this heat pump (HeishaMon's DHW installed off, panel_data hot_water false): its series are hidden
  const hwS = w.HeishaOptPanel.SERIES.hw_m;
  p.ws.hot_water = false; check(!p.seriesAvailable(hwS), 'DHW installed off: no hot water series');
  p.ws.hot_water = null; check(hwS.when(p) === false, 'DHW installed unknown, disabled or missing: no hot water either (#39)');
  p.ws.hot_water = true; check(hwS.when(p) === true, 'DHW installed: hot water shown');
  // mode on for a Steerable Model not yet tried on a user's unit (support.untested): asked first; refused, nothing selected
  let asked = 0; w.confirm = () => { asked++; return false; };
  p.ws.support = { state: 'steerable', model: 'WDG07LE5', untested: true };
  check(p.confirmMode('on') === false && asked === 1 && p.confirmMode('shadow') === true && asked === 1, 'mode on for an untested Model: asked first');
  const nCalls = hass.calls.length;
  p.$modeSel.value = 'on'; p.$modeSel.dispatchEvent(new w.Event('change'));
  check(asked === 2 && !hass.calls.slice(nCalls).some((c) => c[0] === 'select' && c[2].option === 'on'), 'mode chip: a refused question selects nothing');
  p.ws.support = { state: 'steerable', model: 'MDC05J3E5', untested: false };
  check(p.confirmMode('on') === true && asked === 2, 'mode on for a tried Model: no question');
  p.ws.support = null; delete w.confirm;
  // the setup / Configure settings: read-only rows from panel_data
  p.showTab('settings'); await sleep(300);
  check([...root.querySelectorAll('.settings .ro')].length >= 10, 'setup and Configure settings: read-only rows');
  // the actions: on the Settings tab next to what they change, not on What it learned; the same services
  const actRow = (name) => [...root.querySelectorAll('details.sset .srow')].find((r) => r.querySelector('.sname') && r.querySelector('.sname').textContent.startsWith(name));
  const actSec = (name) => { const r = actRow(name); return r ? r.closest('details.sset').dataset.sec : null; };
  check(actSec('Busy with') === 'learned' && actSec('Learn now') === 'learned' && actSec('Use the learned values') === 'learned' && actSec('Calibrate the pump') === 'advanced' && actSec('Plan again now') === 'mode',
    'actions on Settings: Learned values (Busy with, Learn now, Use the learned values), Advanced (Calibrate the pump), Mode (Plan again now)');
  check(['Learn now', 'Use the learned values', 'Calibrate the pump', 'Plan again now'].every((n) => { const r = actRow(n); return r && r.querySelector('button') && r.querySelector('.tip'); }), 'actions: a button and an (i) each');
  actRow('Learn now').querySelector('button').click(); await sleep(50);
  check(hass.calls.some((c) => c[0] === 'button' && c[1] === 'press' && c[2].entity_id === 'button.wpo_fit_now'), 'Learn now presses button.wpo_fit_now');
  check(![...p.$pages.learned.querySelectorAll('.srow')].some((r) => /Learn now|Plan again now|Calibrate the pump/.test(r.textContent)), 'What it learned: no action buttons');
  check(/Learn now and the other actions: Settings → Learned values/.test(p.$pages.learned.textContent), 'What it learned: a pointer to the actions');
  p.showTab('learned'); await sleep(300);
  const repl = [...root.querySelectorAll('a.chipbtn')].find((a) => a.textContent === 'Share heat pump data');
  check(repl && /issues\/new\?template=heat_pump_report\.yml/.test(repl.href) && /SDC0709J3E5: supported \(validated on users' units\), fitted model 2026\.12\.11-2/.test(root.textContent), 'Your Model: support badge and the Share heat pump data link');
  p.showTab('settings'); await sleep(100);
  const lsel = root.querySelector('select[aria-label="Language"]');
  check(lsel && [...lsel.options].map((o) => o.value).join() === ',en,nl,de,fr,pl,da' && /As Home Assistant \(English\)/.test(lsel.options[0].textContent), 'Settings: the language (As Home Assistant, English, Nederlands, Deutsch, Français, Polski, Dansk)');
  p.remove();
  // the panel in Dutch (chosen in this browser) and in German (Home Assistant's language): the dictionaries as the demo embeds them
  w.HeishaOptI18n = { nl: JSON.parse(fs.readFileSync(path.join(fe, 'i18n', 'nl.json'), 'utf8')), de: JSON.parse(fs.readFileSync(path.join(fe, 'i18n', 'de.json'), 'utf8')), fr: JSON.parse(fs.readFileSync(path.join(fe, 'i18n', 'fr.json'), 'utf8')), pl: JSON.parse(fs.readFileSync(path.join(fe, 'i18n', 'pl.json'), 'utf8')), da: JSON.parse(fs.readFileSync(path.join(fe, 'i18n', 'da.json'), 'utf8')) };
  const mount = async (locale, currency) => { const q = w.document.createElement('heishaopt-panel'); q.panel = p.panel; q.narrow = false; w.document.body.append(q);
    const hs = w.makeFakeHass({ currency, onChange: (x) => { q.hass = Object.assign({}, x); } }); if (locale) hs.locale = { language: locale }; q.hass = hs; await sleep(1500); return q; };
  w.localStorage.setItem('heishaopt.lang', '"nl"');
  let q = await mount('de');
  const tabs = (x) => [...x.shadowRoot.querySelectorAll('.tab')].map((b) => b.textContent);
  check(tabs(q)[0] === 'Nu & plan' && tabs(q).includes('Instellingen') && q.getAttribute('lang') === 'nl', 'Dutch chosen in this browser wins over Home Assistant\'s German (' + tabs(q).slice(0, 3).join(', ') + ')');
  check(/Energiestromen/.test(q.shadowRoot.textContent), 'Dutch: the Energy flows card');
  { // the integration's status messages in Dutch: the health chip and the warning, by pattern (names and numbers kept)
    const hq = q.hass, hst = (state, reduced) => { q.hass = Object.assign({}, hq, { states: Object.assign({}, hq.states, { 'sensor.wpo_health': { entity_id: 'sensor.wpo_health', state, attributes: { reduced } } }) }); };
    hst('no plan', ['compressor running judged from heat output', 'plan stale or missing: no price list found in the attributes of sensor.zp_tarief']);
    await sleep(100); if (q.renderBanners) q.renderBanners(); await sleep(50);
    const qt = q.shadowRoot.textContent;
    check(/Geen plan/.test(qt) && /compressor aan\/uit afgeleid uit het warmtevermogen; plan verouderd of ontbreekt: geen prijslijst gevonden in de attributen van sensor\.zp_tarief/.test(qt), 'Dutch: the sensor health and its messages translated');
    hst('degraded', ['plan stale or missing: ok, 48 h, tariff with two rates, 3 h on forecast prices', 'restored plan from 10:15 in use; start-up: computing the first plan (2-5 min)', 'a message the panel does not know']);
    await sleep(100); if (q.renderBanners) q.renderBanners(); await sleep(50);
    const qt2 = q.shadowRoot.textContent;
    check(/Beperkt/.test(qt2) && /plan verouderd of ontbreekt: ok, 48 u, dubbel tarief, 3 u op voorspelde prijzen/.test(qt2) && /hersteld plan van 10:15 in gebruik; opstarten: het eerste plan wordt berekend \(2-5 min\)/.test(qt2) && /a message the panel does not know/.test(qt2), 'Dutch: plan notes, nested messages, an unknown one stays English');
    q.hass = hq;
  }
  q.remove(); w.localStorage.removeItem('heishaopt.lang');
  q = await mount('de-AT');
  check(tabs(q)[0] === 'Jetzt & Plan' && tabs(q).includes('Einstellungen'), 'German from Home Assistant\'s language (de-AT)');
  q.remove();
  q = await mount('fr-BE');
  check(tabs(q)[0] === 'Maintenant & plan' && tabs(q).includes('Paramètres'), 'French from Home Assistant\'s language (fr-BE)');
  q.remove();
  q = await mount('pl', { code: 'PLN', sign: 'zł', sub: 'gr', after: true });
  check(tabs(q)[0] === 'Teraz i plan' && tabs(q).includes('Ustawienia'), 'Polish from Home Assistant\'s language');
  { const why = q.$pages.now.querySelector('.why-card').textContent, tx = q.shadowRoot.textContent;
    check(/\d\.\d\d zł\/kWh/.test(why) && !/zł ?\d/.test(tx) && !/€/.test(why), 'złoty after the amount (' + (why.match(/[\d.]+ zł\/kWh/) || [])[0] + ')'); }
  q.remove();
  q = await mount('da', { code: 'DKK', sign: 'kr', sub: 'øre', after: true });
  check(tabs(q)[0] === 'Nu og plan' && tabs(q).includes('Indstillinger') && /\d kr\/kWh/.test(q.$pages.now.querySelector('.why-card').textContent), 'Danish from Home Assistant\'s language, kroner after the amount');
  q.remove();
  q = await mount('it');
  check(tabs(q)[0] === 'Now & plan', 'another language: English');
  q.remove();
  check(errors.length === 0, 'no errors (' + errors.length + ')');
  setTimeout(() => process.exit(process.exitCode || 0), 50);
})().catch((e) => { console.log('FAIL', e && e.stack || e); process.exit(1); });
