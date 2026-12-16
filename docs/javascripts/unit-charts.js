// The unit pages' charts (tools/modelbuild/unit_pages): each <div class="unit-chart" data-chart="cN"> has its figure
// (Plotly data and layout) in <script type="application/json" data-chart-data="cN">. Plotly is self-hosted
// (models/assets/plotly.min.js, copied from the plotly package by the generator) and loaded only on pages with a chart.
// The theme follows Material's light / dark palette: transparent background, the page's text colour, a neutral grid.
(function () {
  var me = document.currentScript && document.currentScript.src;
  var base = me ? me.replace(/javascripts\/unit-charts\.js.*$/, '') : '';

  function theme() {
    var s = getComputedStyle(document.body);
    var dark = (document.body.getAttribute('data-md-color-scheme') || '') === 'slate';
    var fg = (s.getPropertyValue('--md-default-fg-color') || '').trim() || (dark ? '#e2e4e9' : '#1f2937');
    var grid = dark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.10)';
    var axis = {gridcolor: grid, zerolinecolor: grid, linecolor: grid, tickcolor: grid, automargin: true};
    return {
      paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)',
      font: {color: fg, family: s.getPropertyValue('--md-text-font-family') || undefined, size: 12},
      xaxis: axis, yaxis: axis,
      hoverlabel: {bgcolor: dark ? '#2e303e' : '#ffffff', font: {color: fg}},
      legend: {bgcolor: 'rgba(0,0,0,0)'}
    };
  }

  function merge(a, b) {
    var out = {};
    var k;
    for (k in a) out[k] = a[k];
    for (k in b) {
      out[k] = (b[k] && typeof b[k] === 'object' && !Array.isArray(b[k]) && a[k] && typeof a[k] === 'object')
        ? merge(a[k], b[k]) : b[k];
    }
    return out;
  }

  function draw() {
    var t = theme();
    document.querySelectorAll('.unit-chart').forEach(function (el) {
      var src = document.querySelector('script[data-chart-data="' + el.getAttribute('data-chart') + '"]');
      if (!src) return;
      var fig = el._fig || (el._fig = JSON.parse(src.textContent));
      var layout = merge(fig.layout || {}, t);
      ['xaxis', 'yaxis'].forEach(function (a) { layout[a] = merge(t[a], (fig.layout || {})[a] || {}); });
      window.Plotly.react(el, fig.data, layout, {responsive: true, displaylogo: false,
        modeBarButtonsToRemove: ['select2d', 'lasso2d']});
    });
  }

  function start() {
    if (!document.querySelector('.unit-chart')) return;
    var go = function () {
      draw();
      new MutationObserver(draw).observe(document.body, {attributes: true, attributeFilter: ['data-md-color-scheme']});
      document.querySelectorAll('details').forEach(function (d) {
        d.addEventListener('toggle', function () { if (d.open) window.dispatchEvent(new Event('resize')); });
      });
    };
    if (window.Plotly) return go();
    var s = document.createElement('script');
    s.src = base + 'models/assets/plotly.min.js';
    s.onload = go;
    document.head.appendChild(s);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
