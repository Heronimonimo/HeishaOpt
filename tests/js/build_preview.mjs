// Build a self-contained HTML preview of the HeishaOpt panel with synthetic data (tests/js/fake_hass.js):
// uPlot, the panel and the fake hass inlined, a light/dark toggle and a desktop/phone width toggle.
// Usage: node tests/js/build_preview.mjs <out.html>
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url)), fe = join(here, '..', '..', 'custom_components', 'wp_optimizer', 'frontend');
const read = (p) => readFileSync(p, 'utf8').replace(/<\/script/gi, '<\\/script');
const out = process.argv[2] || 'panel_preview.html';
const version = JSON.parse(readFileSync(join(fe, '..', 'manifest.json'), 'utf8')).version;   // shown in the bar
const html = `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>HeishaOpt panel preview (synthetic data)</title>
<style>
  body { margin: 0; font-family: Roboto, system-ui, sans-serif; }
  body.light { --primary-background-color: #fafafa; --card-background-color: #fff; --primary-text-color: #212121; --secondary-text-color: #727272; --divider-color: rgba(0,0,0,.12);
    --primary-color: #03a9f4; --secondary-background-color: #e5e5e5; --app-header-background-color: #fff; --app-header-text-color: #212121; --error-color: #db4437; --warning-color: #ffa600; background: #fafafa; }
  body.dark { --primary-background-color: #111111; --card-background-color: #1c1c1c; --primary-text-color: #e1e1e1; --secondary-text-color: #9b9b9b; --divider-color: rgba(225,225,225,.12);
    --primary-color: #03a9f4; --secondary-background-color: #282828; --app-header-background-color: #1c1c1c; --app-header-text-color: #e1e1e1; --error-color: #ef5350; --warning-color: #ffa600; background: #111; }
  .pv { display: flex; gap: 8px; align-items: center; padding: 8px 12px; font-size: 13px; background: #263238; color: #fff; flex-wrap: wrap; }
  .pv button { border: 1px solid #fff6; background: none; color: #fff; border-radius: 12px; padding: 3px 10px; cursor: pointer; }
  .pv b { margin-right: 8px; }
  .frame { margin: 0 auto; transition: max-width .2s; } .frame.phone { max-width: 390px; border: 1px solid #8888; }
</style></head>
<body class="light">
<div class="pv"><b>HeishaOpt ${version} panel — preview with synthetic data</b>
  <button id="theme">Light / dark</button><button id="width">Desktop / phone width</button>
  <span>Drag across a graph to zoom; double-click resets. Settings write to the fake data only.</span></div>
<div class="frame" id="frame"></div>
<script>${read(join(fe, 'vendor', 'uPlot.iife.min.js'))}</script>
<script>
${read(join(here, 'mdi_icons.js'))}
customElements.define('ha-icon', class extends HTMLElement { connectedCallback() {   // HA's <ha-icon>, from the icon paths
  const d = MDI_ICONS[this.getAttribute('icon')] || ''; const sz = 'var(--mdc-icon-size, 24px)';
  this.style.cssText = 'display:inline-flex;width:' + sz + ';height:' + sz + ';flex:none';
  this.innerHTML = '<svg viewBox="0 0 24 24" width="100%" height="100%" fill="currentColor"><path d="' + d + '"/></svg>'; } });
customElements.define('ha-menu-button', class extends HTMLElement {});
${read(join(here, 'fake_hass.js'))}
${read(join(fe, 'heishaopt-panel.js'))}
let dark = false; const frame = document.getElementById('frame');
const panel = document.createElement('heishaopt-panel');
const mk = () => makeFakeHass({ dark, onChange: (hs) => { panel.hass = Object.assign({}, hs); } });
panel.panel = { config: { static: '.', version: 'preview' } }; panel.narrow = false;
frame.append(panel); panel.hass = mk();
document.getElementById('theme').onclick = () => { dark = !dark; document.body.className = dark ? 'dark' : 'light'; const hs = panel.hass; panel.hass = Object.assign({}, hs, { themes: { darkMode: dark } }); };
document.getElementById('width').onclick = () => { frame.classList.toggle('phone'); panel.narrow = frame.classList.contains('phone'); };
</script></body></html>`;
writeFileSync(out, html);
console.log('wrote', out, Math.round(html.length / 1024), 'KB');
