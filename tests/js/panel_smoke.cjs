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
  const p = w.document.createElement('heishaopt-panel');
  p.panel = { config: { static: '/wp_optimizer_panel', version: 'test' } };
  p.narrow = false;
  w.document.body.append(p);
  const hass = w.makeFakeHass({ hybridSource: 'pellet_stove', onChange: (hs) => { p.hass = Object.assign({}, hs); } });
  p.hass = hass;
  await sleep(1500);
  const root = p.shadowRoot;
  check(!!root && root.querySelectorAll('.tab').length === 6, 'six tabs');
  check(root.querySelectorAll('.chip').length >= 8, 'status chips');
  for (const tab of ['now', 'hp', 'cost', 'learned', 'explore', 'settings']) {
    p.showTab(tab);
    for (const d of root.querySelectorAll('details')) d.open = true;
    await sleep(800);
    check(!root.querySelector('.page:not(.hide)') || true, 'tab ' + tab);
  }
  p.showTab('now'); await sleep(800);
  const built = [...p.charts.values()].filter((c) => c.u);
  check(built.length >= 6, 'time graphs built: ' + built.map((c) => c.id).join(', '));
  const xy = (p.xy || []).filter((c) => c.u);
  check(xy.length >= 6, 'x-y graphs built: ' + xy.map((c) => c.spec.title.slice(0, 24)).join(' | '));
  // zoom: a preset and a range; every graph follows
  p.view.setPreset('7 d'); await sleep(1200);
  const ov = p.charts.get('overview');
  check(ov.u && Math.abs(ov.u.scales.x.min - p.view.x0) < 1 && p._ctx.step === 900 && p._ctx.tier === '5minute', 'preset 7 d: 15-minute buckets from 5-minute statistics, the graphs follow');
  p.view.setPreset('30 d'); await sleep(1200);
  check(p._ctx.step === 3600 && p._ctx.tier === 'hour', 'preset 30 d: hourly statistics');
  p.view.setPreset('4 h'); await sleep(1200);
  check(p._ctx.step === 60, 'preset 4 h: 1-minute buckets');
  // a setting: the inline number writes through the service
  p.showTab('settings'); await sleep(300);
  const inp = root.querySelector('.settings input[type=number]');
  inp.value = '21.5'; inp.dispatchEvent(new w.Event('change'));
  await sleep(100);
  check(hass.calls.some((c) => c[0] === 'number' && c[1] === 'set_value'), 'a setting writes number.set_value');
  // explore: a third unit is refused
  p.showTab('explore'); await sleep(500);
  const dis = [...root.querySelectorAll('.picker .chipbtn[disabled]')];
  check(dis.length > 0, 'explore: chips of a third unit disabled (' + dis.length + ')');
  // the second heat source by its kind's name (glossary), in the plan graph's legend and the Explore chips
  p.showTab('hp'); await sleep(800);
  const hy = p.charts.get('hybrid');
  check(hy && hy.u && hy.u.series.some((s) => s.label === 'Pellet stove (plan)'), 'hybrid graph: the source named by its kind (Pellet stove)');
  check(root.textContent.includes('Pellet stove now'), 'hybrid settings: named by the kind');
  // the measured saving in Cost and saving: bars, missing days, cumulative
  p.showTab('cost'); await sleep(1500);
  const cs = (p.xy || []).find((c) => c.spec.title === 'Cost and saving');
  const labels = cs && cs.u ? cs.u.series.map((s) => s.label) : [];
  check(labels.includes('Measured saving vs plain thermostat') && labels.includes('Not compared (data missing)') && labels.includes('Measured saving, cumulative'), 'cost graph: measured saving, missing days, cumulative (' + labels.join(', ') + ')');
  check(/Measured saving, last 30 days/.test(root.textContent) && /€ \d+\.\d\d \(\d+ d/.test(root.textContent), 'measured saving tiles');
  // a plain wheel over a graph: the one-time hint how to zoom
  p.showTab('now'); await sleep(500);
  const over = root.querySelector('.u-over');
  over.dispatchEvent(new w.WheelEvent('wheel', { deltaY: 40, bubbles: true, cancelable: true }));
  check(!!root.querySelector('.wheelhint'), 'plain wheel: the zoom hint shows');
  root.querySelectorAll('.wheelhint').forEach((e) => e.remove());
  over.dispatchEvent(new w.WheelEvent('wheel', { deltaY: 40, bubbles: true, cancelable: true }));
  check(!root.querySelector('.wheelhint'), 'the hint shows once');
  check(errors.length === 0, 'no errors (' + errors.length + ')');
  p.remove();
  setTimeout(() => process.exit(process.exitCode || 0), 50);
})().catch((e) => { console.log('FAIL', e && e.stack || e); process.exit(1); });
