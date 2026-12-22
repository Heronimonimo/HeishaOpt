// Build a self-contained HTML preview of the HeishaOpt panel with synthetic data (tests/js/fake_hass.js):
// uPlot, the panel and the fake hass inlined; dark (the panel's own button switches to light, in this browser).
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
  .pv { display: flex; gap: 8px; align-items: center; box-sizing: border-box; min-height: 40px; padding: 4px 12px; font-size: 13px; background: #263238; color: #fff; flex-wrap: wrap; }
  .pv b { margin-right: 8px; }   /* the bar is 40 px high: tools/docs_screenshot.py clips it off (TOP) */
  heishaopt-panel { min-height: calc(100vh - 40px); }
</style></head>
<body class="dark">
<div class="pv"><b>HeishaOpt ${version} panel — preview with synthetic data</b>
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
window.HeishaOptI18n = { nl: ${read(join(fe, 'i18n', 'nl.json'))}, de: ${read(join(fe, 'i18n', 'de.json'))}, fr: ${read(join(fe, 'i18n', 'fr.json'))}, pl: ${read(join(fe, 'i18n', 'pl.json'))}, da: ${read(join(fe, 'i18n', 'da.json'))} };   // the panel's translations (Settings → Panel → Language)
${read(join(fe, 'heishaopt-panel.js'))}
const frame = document.getElementById('frame');
const panel = document.createElement('heishaopt-panel');
const mk = () => makeFakeHass({ dark: true, onChange: (hs) => { panel.hass = Object.assign({}, hs); } });
panel.panel = { config: { static: '.', version: '${version}' } }; panel.narrow = false;
frame.append(panel); panel.hass = mk();
</script></body></html>`;
writeFileSync(out, html);
console.log('wrote', out, Math.round(html.length / 1024), 'KB');
