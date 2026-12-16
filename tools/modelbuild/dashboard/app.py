"""HeishaOpt model-build dashboard (ADR-0011 decision 16): read-only, local.

    pip install -r requirements-dashboard.txt
    streamlit run tools/modelbuild/dashboard/app.py

Views: Scores (KEYMARK, Panasonic and weather-weighted table-electricity error per Model across rounds and study sets,
with the change against the current round), Parameters (each fitted parameter of a Series across rounds and sets,
with its bounds), Points vs model (each public point of a Model against the model), Frequency limits (per outdoor
grid point with each value's origin, the Model's state and its log readings), Map slices (COP and heat at the
maximum and minimum frequency against the outdoor temperature) and Map difference (two rounds, sets or development
maps of a Model as heatmaps, and a summary across the Models). The data come from data.py; the only files written are
the caches under the git-ignored tools/modelbuild/.cache/dashboard/.
"""
from __future__ import annotations

import glob
import html
import os
import sys

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data as D  # noqa: E402

st.set_page_config(page_title='HeishaOpt model build', layout='wide')

try:                     # st.dataframe needs pyarrow (no wheel for every platform, e.g. Windows on ARM)
    import pyarrow  # noqa: F401
    ARROW = True
except ImportError:
    ARROW = False

LINE = dict(width=1.5)
MARK = dict(size=7)


@st.cache_data(show_spinner=False)
def _sources():
    return D.sources()


@st.cache_data(show_spinner=False)
def _score(path: str, digest: str) -> dict:
    """One set's scores; `digest` (the file's hash) is part of the key so an edited set is scored again."""
    return D.score_set(path)


def score_cached(path: str) -> dict:
    return _score(path, D.file_hash(path))


@st.cache_data(show_spinner=False)
def _points(path: str, digest: str) -> dict:
    return D.set_points(path)


def points_cached(path: str) -> dict:
    return _points(path, D.file_hash(path))


@st.cache_data(show_spinner=False)
def _frequency(code: str, round_name: str, stamp: float) -> dict:
    return D.frequency_view(code, round_name)


def _hw_stamp() -> float:
    """Changes when a Model file, a Frequency log, a round or the maps manifest changes."""
    fs = (glob.glob(os.path.join(D.MB, 'hw', 'hardware', '*', '*.yaml')) + glob.glob(os.path.join(D.CUR.ROUNDS, '*', '*.yaml'))
          + [D.MANIFEST])
    return max([os.path.getmtime(f) for f in fs if os.path.exists(f)] + [0.0]) + len(fs)


@st.cache_data(show_spinner=False)
def _map_sources(stamp: float):
    return D.map_sources()


@st.cache_data(show_spinner=False)
def _source_models(key: str, stamp: float) -> list[str]:
    return D.source_models(key)


@st.cache_data(show_spinner=False)
def _grid(code: str, key: str, stamp: float) -> dict:
    return D.model_grid(code, key)


def _stamp() -> float:
    """Changes when a development map or a set is added or rewritten: part of the session caches' keys."""
    fs = glob.glob(os.path.join(D.MAPS_DIR, '*', '*.map.gz')) + glob.glob(os.path.join(D.CUR.ROUNDS, '*', '*', '*.json'))
    return max([os.path.getmtime(f) for f in fs] + [0.0]) + len(fs)


def grid_cached(code: str, key: str) -> dict:
    return _grid(code, key, _stamp())


@st.cache_data(show_spinner=False)
def _parameters(series: str, keys: tuple, digests: tuple):
    return D.parameters(series, list(keys))


TWO = ('%', 'Δ')          # columns shown with 2 decimals: the scores and their changes


def _fmt(col: str, v) -> str:
    if v is None or (isinstance(v, float) and v != v):
        return ''
    if isinstance(v, float):
        return f'{v:.2f}' if any(t in col for t in TWO) else f'{v:.4g}'
    return html.escape(str(v))


def _sortable(df: pd.DataFrame, index: bool = True) -> None:
    """A sortable HTML table (click a header; again to reverse): sticky header, striped rows, numbers right-aligned,
    a negative Δ (better) tinted green and a positive one red. Used where st.dataframe cannot run (no pyarrow)."""
    if index:
        df = df.reset_index()
    dark = (getattr(st.context, 'theme', None) and st.context.theme.type) != 'light'
    fg, bg, head, stripe, line = (('#e6e6e6', '#0e1117', '#262730', '#161a22', '#333') if dark else
                                  ('#262730', '#ffffff', '#f0f2f6', '#f8f9fb', '#ddd'))
    good, bad = ('rgba(46,160,67,.25)', 'rgba(248,81,73,.25)')
    cols = [str(c) for c in df.columns]
    rows = []
    for rec in df.itertuples(index=False):
        tds = []
        for c, v in zip(cols, rec):
            num = isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
            tint = ''
            if num and c.startswith('Δ') and abs(v) >= 0.005:
                tint = f' style="background:{good if v < 0 else bad}"'
            key = f' data-v="{v}"' if num else ''
            tds.append(f'<td class="{"n" if num else "t"}"{key}{tint}>{_fmt(c, v)}</td>')
        rows.append('<tr>' + ''.join(tds) + '</tr>')
    ths = ''.join(f'<th data-i="{i}">{html.escape(c)}<span></span></th>' for i, c in enumerate(cols))
    height = min(640, 38 + 31 * len(rows))
    components.html(f"""<style>
body{{margin:0;font:13px "Source Sans Pro",sans-serif;color:{fg};background:{bg}}}
.w{{max-height:{height}px;overflow:auto;border:1px solid {line};border-radius:6px}}
table{{border-collapse:collapse;width:100%}}
th{{position:sticky;top:0;background:{head};text-align:left;padding:6px 8px;cursor:pointer;white-space:nowrap;
   border-bottom:1px solid {line};user-select:none}}
th span{{opacity:.6;margin-left:4px}}
td{{padding:5px 8px;border-bottom:1px solid {line};white-space:nowrap}}
td.n{{text-align:right;font-variant-numeric:tabular-nums}}
tbody tr:nth-child(even){{background:{stripe}}}
tbody tr:hover{{outline:1px solid {line}}}
</style><div class="w"><table><thead><tr>{ths}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<script>
const tb=document.querySelector('tbody');let last=-1,dir=1;
document.querySelectorAll('th').forEach(th=>th.onclick=()=>{{
  const i=+th.dataset.i;dir=(i===last)?-dir:1;last=i;
  document.querySelectorAll('th span').forEach(s=>s.textContent='');th.querySelector('span').textContent=dir>0?'▲':'▼';
  const key=td=>td.dataset.v!==undefined?parseFloat(td.dataset.v):null;
  [...tb.rows].sort((a,b)=>{{const x=a.cells[i],y=b.cells[i],kx=key(x),ky=key(y);
    if(kx===null&&ky===null)return dir*x.textContent.localeCompare(y.textContent,undefined,{{numeric:true}});
    if(kx===null)return 1;if(ky===null)return -1;return dir*(kx-ky);}}).forEach(r=>tb.appendChild(r));
}});
</script>""", height=height + 4, scrolling=False)


def _table(df: pd.DataFrame, **kw) -> None:
    """st.dataframe where pyarrow is installed; else the sortable HTML table (_sortable)."""
    if ARROW:
        st.dataframe(df, width='stretch', **kw)
    else:
        _sortable(df, index=kw.get('hide_index') is not True)


def _fig(title: str, ytitle: str, xtitle: str = '') -> go.Figure:
    f = go.Figure()
    f.update_layout(title=title, height=380, margin=dict(l=10, r=10, t=50, b=10), hovermode='closest',
                    legend=dict(orientation='h', yanchor='bottom', y=1.0, x=0), yaxis_title=ytitle,
                    xaxis_title=xtitle)
    return f


# ------------------------------------------------------------------------------------------------------ sidebar
src = _sources()
rounds = [s for s in src if s['kind'] == 'round']
studies = [s for s in src if s['kind'] == 'study']
label = {s['key']: s['label'] for s in src}
cur = D.current_round()

st.sidebar.title('Model build')
st.sidebar.caption(f'Current round: **{cur or "none"}** (config/current_round.yaml). Read-only.')
pick_rounds = st.sidebar.multiselect('Fit rounds', [s['key'] for s in rounds], default=[s['key'] for s in rounds],
                                     format_func=label.get)
pick_studies = st.sidebar.multiselect('Study sets', [s['key'] for s in studies], default=[], format_func=label.get,
                                      help='Partial or experimental fits (studies/params): never current.')
keys = pick_rounds + pick_studies
series_all = sorted({s for k in keys for s in next(x for x in src if x['key'] == k)['sets'] if s != '?'})
VIEWS = ['Scores', 'Parameters', 'Points vs model', 'Frequency limits', 'Map slices', 'Map difference']
view = st.sidebar.radio('View', VIEWS)

if not keys and view not in ('Frequency limits', 'Map slices', 'Map difference'):
    st.info('Choose at least one round or study set in the sidebar.')
    st.stop()

# ------------------------------------------------------------------------------------------------------ Scores
if view == 'Scores':
    st.header('Scores')
    st.caption('Table electricity error per Model, model vs table (%), as `simple.model --score-only` scores a set: '
               'KEYMARK (kmod / kmin / kmax points), Panasonic (pan points, also those pinned at the maximum), and '
               'weighted by the EN 14825 average climate (bin hours; `climate_scores`, the score check_model shows). '
               'Δ: change against the current round, in points (negative is better).')
    pick_series = st.multiselect('Series', series_all, default=series_all)
    if not pick_series:
        st.stop()
    with st.spinner('Scoring the sets (cached after the first time)…'):
        rows, problems = D.scores(keys, series=pick_series, score=score_cached)
    for p in problems:
        st.warning(p)
    if not rows:
        st.info('No scores for this choice.')
        st.stop()
    df = pd.DataFrame(rows)
    cols = {'series': 'Series', 'model': 'Model', 'source': 'Source',
            'keymark_mape': 'KEYMARK %', 'd_keymark': 'Δ KEYMARK', 'keymark_n': 'KEYMARK n',
            'pan_mape': 'Panasonic %', 'd_pan': 'Δ Panasonic', 'pan_n': 'Panasonic n',
            'weighted_mape': 'Weather-weighted %', 'd_weighted': 'Δ weighted',
            'weighted_energy_mape': 'Energy-weighted %', 'all_mape': 'All %', 'unsolved': 'Unsolved', 'set': 'Set'}
    show = df[list(cols)].rename(columns=cols)
    _table(show, hide_index=True,
           column_config={c: st.column_config.NumberColumn(format='%.2f') for c in
                          ('KEYMARK %', 'Δ KEYMARK', 'Panasonic %', 'Δ Panasonic', 'Weather-weighted %',
                           'Δ weighted', 'Energy-weighted %', 'All %')})
    metric = st.selectbox('Chart', ['keymark_mape', 'pan_mape', 'weighted_mape'],
                          format_func={'keymark_mape': 'KEYMARK %', 'pan_mape': 'Panasonic %',
                                       'weighted_mape': 'Weather-weighted %'}.get)
    order = list(dict.fromkeys(df.sort_values(['series', 'model'])['model']))
    f = _fig(cols[metric] + ' per Model', 'MAPE %')
    for s_label, g in df.groupby('source', sort=False):
        g = g.set_index('model').reindex(order)
        f.add_trace(go.Scatter(x=order, y=g[metric], name=s_label, mode='lines+markers', line=LINE, marker=MARK,
                               connectgaps=False))
    f.update_layout(showlegend=df['source'].nunique() >= 2)
    st.plotly_chart(f, width='stretch', theme='streamlit')
    st.caption(f"{len(rows)} rows. Scores are cached in tools/modelbuild/.cache/dashboard/ by the set file's hash; "
               'delete that folder after a change to the model code or the table points.')

# ------------------------------------------------------------------------------------------------------ Parameters
elif view == 'Parameters':
    st.header('Parameters')
    st.caption('Each fitted parameter (the set\'s free_final) of a Series across the chosen rounds and sets. Bounds '
               'are the fit\'s own clamps (simple/model.py make_unpack, with the set\'s cv_range / pf_range / '
               'e1_rel); a value within 0.1 % of the range from a bound is "at", within 2 % "near".')
    if not series_all:
        st.stop()
    series = st.selectbox('Series', series_all)
    srcs_s = [k for k in keys if series in next(x for x in src if x['key'] == k)['sets']]
    digests = tuple(D.file_hash(next(x for x in src if x['key'] == k)['sets'][series]) for k in srcs_s)
    rows = _parameters(series, tuple(srcs_s), digests)
    if not rows:
        st.info(f'No chosen round or set has a parameter set for {series}.')
        st.stop()
    df = pd.DataFrame(rows)
    wide = df.pivot_table(index='param', columns='source', values='value', aggfunc='first')
    wide = wide[[label[k] for k in srcs_s if label[k] in wide.columns]]
    bounds = df.groupby('param').agg(lo=('lo', 'first'), hi=('hi', 'first'))
    flags = df[df['flag'] != ''].groupby('param')['flag'].apply(
        lambda s: '; '.join(f'{src_}: {fl}' for src_, fl in zip(df.loc[s.index, 'source'], s)))
    table = wide.join(bounds).join(flags.rename('at / near a bound'))
    table['at / near a bound'] = table['at / near a bound'].fillna('')
    _table(table)

    nsrc = len(srcs_s)
    f = _fig('Place of each parameter within its bounds (0 = lower, 1 = upper)', 'position in bounds')
    for s_label, g in df.groupby('source', sort=False):
        g = g.dropna(subset=['pos'])
        f.add_trace(go.Scatter(x=g['param'], y=g['pos'], name=s_label, mode='markers', marker=MARK,
                               customdata=g[['value', 'lo', 'hi', 'flag']].values,
                               hovertemplate='%{x}: %{customdata[0]:.4g} in [%{customdata[1]:.4g}, '
                                             '%{customdata[2]:.4g}] %{customdata[3]}<extra>' + s_label + '</extra>'))
    for y in (0.0, 1.0):
        f.add_hline(y=y, line=dict(width=1, dash='dot', color='gray'))
    f.update_layout(showlegend=nsrc >= 2, yaxis_range=[-0.05, 1.05])
    st.plotly_chart(f, width='stretch', theme='streamlit')

    param = st.selectbox('One parameter across the sources', sorted(df['param'].unique()))
    g = df[df['param'] == param]
    f = _fig(f'{param} ({series})', param)
    f.add_trace(go.Scatter(x=g['source'], y=g['value'], name=param, mode='lines+markers', line=LINE, marker=MARK))
    lo, hi = g['lo'].dropna(), g['hi'].dropna()
    if len(lo):
        f.add_hline(y=float(lo.iloc[0]), line=dict(width=1, dash='dot', color='gray'), annotation_text='lower bound')
    if len(hi):
        f.add_hline(y=float(hi.iloc[0]), line=dict(width=1, dash='dot', color='gray'), annotation_text='upper bound')
    f.update_layout(showlegend=False)
    st.plotly_chart(f, width='stretch', theme='streamlit')


# ------------------------------------------------------------------------------------------------------ helpers (maps)
FLOW_COLORS = ['#3b82f6', '#f59e0b', '#ef4444', '#10b981', '#8b5cf6', '#06b6d4', '#ec4899', '#84cc16']
WORST = '#e11d48'                   # the worst points' ring: readable on the light and the dark background


def _flow_color(tw: float, flows: list) -> str:
    return FLOW_COLORS[flows.index(tw) % len(FLOW_COLORS)] if tw in flows else 'gray'


def _fig2(title: str, ytitle: str, xtitle: str = '', height: int = 400) -> go.Figure:
    """_fig with room for a legend row between the title and the plot."""
    f = _fig(title, ytitle, xtitle)
    f.update_layout(height=height, margin=dict(l=10, r=10, t=90, b=10), title=dict(text=title, y=0.97, yanchor='top'),
                    legend=dict(orientation='h', yanchor='bottom', y=1.02, x=0))
    return f


def _pick_model(options: list[str], key: str) -> str | None:
    if not options:
        return None
    prev = st.session_state.get('model')
    return st.sidebar.selectbox('Model', options, index=options.index(prev) if prev in options else 0, key=key)


def _map_source_list() -> list[dict]:
    """The rounds and study sets chosen in the sidebar, then every development-map folder."""
    ms = _map_sources(_stamp())
    return [s for s in ms if s['key'] in keys] + [s for s in ms if s['kind'] == 'devmap']


def _dev_map_hint() -> None:
    st.caption('Development maps (ADR-0011 decision 15) live in the git-ignored `tools/modelbuild/.cache/maps/<ROUND>/`, '
               'for comparison only. One Model, e.g.: `python -m tools.modelbuild.build_maps K --name dev --params '
               'tools/modelbuild/rounds/R0/params/K.json --models UDZ09KE5 --map-version dev '
               '--out tools/modelbuild/.cache/maps/R0`.')


# ------------------------------------------------------------------------------------------------------ Points vs model
if view == 'Points vs model':
    st.header('Points vs model')
    st.caption('Each public heating point of a Model (Panasonic tables in `hw/data/panasonic`, KEYMARK declared points '
               'from the CSV of its subtype in `hw/data/keymark`) against the model of the chosen round or set, as '
               '`simple.model --score-only` sees it: the electricity the model needs at the point\'s heat (at a fixed '
               'frequency for KEYMARK min-load points and points capped at the maximum or floored at the minimum, which '
               'then also give the heat the model makes there). Electricity error on the score\'s basis (KEYMARK: '
               'Auxiliary loads taken off, ADR-0010); COP as printed (the model\'s with the same Auxiliary loads added '
               'back). The unit map is this model solved on a grid.')
    with_sets = [k for k in keys]
    src_key = st.sidebar.selectbox('Round or set', with_sets, format_func=label.get, key='pts_src')
    code = _pick_model(_source_models(src_key, _stamp()), 'pts_model')
    if not code:
        st.info('This source fits no Model.')
        st.stop()
    st.session_state['model'] = code
    with st.spinner('Solving the points (cached after the first time)…'):
        rows, problem = D.points(code, src_key, pts=points_cached)
    if problem:
        st.warning(problem)
        st.stop()
    if not rows:
        st.info(f'{code} has no public points (no Panasonic table, no KEYMARK subtype).')
        st.stop()
    nworst = st.slider('Highlight the worst points (largest |electricity error|)', 0, 30, 10)
    rows = D.mark_worst(rows, nworst)
    df = pd.DataFrame(rows)
    sc = df[df['scored'] & df['err_elec_pct'].notna()]
    c1, c2, c3, c4 = st.columns(4)
    for col, name, g in ((c1, 'KEYMARK', sc[sc['source'] == 'KEYMARK']), (c2, 'Panasonic', sc[sc['source'] == 'Panasonic'])):
        col.metric(f'{name} MAPE (electricity)', f"{g['err_elec_pct'].abs().mean():.2f} %" if len(g) else '–',
                   help=f'{len(g)} scored points')
    c3.metric('Scored points', len(sc))
    c4.metric('Public points not scored', int((~df['scored']).sum()))

    mode = st.radio('Charts', ['Predicted vs measured', 'Error vs outdoor temperature'], horizontal=True)
    charts = (('heat_kw', 'heat_pred_kw', 'err_heat_pct', 'Heat kW'), ('cop', 'cop_pred', 'err_cop_pct', 'COP'))
    cols = st.columns(2)
    for col, (meas, pred, err, name) in zip(cols, charts):
        g = sc.dropna(subset=[pred])
        if mode == 'Predicted vs measured':
            f = _fig2(f'{name}: model vs table', f'model {name}', f'table {name}')
            lo = float(min(g[meas].min(), g[pred].min())) if len(g) else 0.0
            hi = float(max(g[meas].max(), g[pred].max())) if len(g) else 1.0
            f.add_trace(go.Scatter(x=[lo, hi], y=[lo, hi], mode='lines', name='1:1',
                                   line=dict(width=1, dash='dot', color='gray'), hoverinfo='skip'))
            xs, ys = g[meas], g[pred]
        else:
            g = g.dropna(subset=[err])
            f = _fig2(f'{name} error, model vs table (%)', 'error %', 'outdoor °C')
            f.add_hline(y=0, line=dict(width=1, dash='dot', color='gray'))
            xs, ys = g['outdoor_c'], g[err]
        nsrc = 0
        for srcname, sym in (('KEYMARK', 'circle'), ('Panasonic', 'diamond')):
            m = g['source'] == srcname
            if not m.any():
                continue
            nsrc += 1
            gg = g[m]
            f.add_trace(go.Scatter(
                x=xs[m], y=ys[m], mode='markers', name=srcname,
                marker=dict(size=8, symbol=sym, color=gg['flow_c'], colorscale='Viridis', cmin=float(df['flow_c'].min()),
                            cmax=float(df['flow_c'].max()), showscale=nsrc == 1,
                            colorbar=dict(title='flow °C', thickness=12, len=0.8)),
                customdata=gg[['outdoor_c', 'flow_c', 'subtype', 'bin', 'regime', 'err_elec_pct']].values,
                hovertemplate=('%{customdata[0]:g} / %{customdata[1]:g} °C, subtype %{customdata[2]} %{customdata[3]}'
                               '<br>%{customdata[4]}<br>electricity error %{customdata[5]:.1f} %<br>x %{x:.3g}, '
                               'y %{y:.3g}<extra>' + srcname + '</extra>')))
        w = g[g['worst'].notna()]
        if len(w):
            wx, wy = (w[meas], w[pred]) if mode == 'Predicted vs measured' else (w['outdoor_c'], w[err])
            f.add_trace(go.Scatter(x=wx, y=wy, mode='markers+text', name='worst', text=w['worst'].astype(int).astype(str),
                                   textposition='top center', textfont=dict(color=WORST, size=10),
                                   marker=dict(size=15, symbol='circle-open', color=WORST, line=dict(width=1.5)),
                                   hoverinfo='skip'))
        f.update_layout(showlegend=True)
        col.plotly_chart(f, width='stretch', theme='streamlit')
    st.caption('Heat: the model\'s heat differs from the table only where it runs at a fixed frequency (min-load, '
               'capped, floored); elsewhere it delivers the point\'s heat (on the 1:1 line). Red rings: the worst '
               'points by |electricity error|, ranked.')

    show = df.copy()
    show['abs'] = show['err_elec_pct'].abs()
    show = show.sort_values(['abs', 'outdoor_c'], ascending=[False, True], na_position='last')
    cols_map = {'worst': 'Worst', 'source': 'Source', 'subtype': 'Subtype', 'climate': 'Climate',
                'application': 'Application', 'bin': 'Bin', 'outdoor_c': 'Outdoor °C', 'flow_c': 'Flow °C',
                'heat_kw': 'Heat kW', 'heat_pred_kw': 'Model heat kW', 'cop': 'COP', 'cop_pred': 'Model COP',
                'err_elec_pct': 'Electricity error %', 'err_cop_pct': 'COP error %', 'err_heat_pct': 'Heat error %',
                'hz': 'Model Hz', 'regime': 'Model runs', 'note': 'Note'}
    _table(show[list(cols_map)].rename(columns=cols_map), hide_index=True)
    st.caption(f'{len(df)} public points of {code}; sorted by |electricity error| (click a header to sort).')

# ------------------------------------------------------------------------------------------------------ Frequency limits
elif view == 'Frequency limits':
    st.header('Frequency limits')
    st.caption('The minimum and maximum compressor frequency a Unit of this Model uses per outdoor grid point '
               '(`limits.resolve`, as the map build and the manifest): a Verified limit (the Model file, with its date) '
               'always wins; else the maximum is the round\'s Fitted maximum, or the Proposal (the Series\' Frequency '
               'log) where the fit does not identify it, and the minimum the Proposal (ADR-0011 decisions 11-13). '
               'Points: the Frequency log\'s readings of this Model.')
    rnames = [s['name'] for s in rounds]
    if not rnames:
        st.info('No Fit round.')
        st.stop()
    rname = st.sidebar.selectbox('Round (its Fitted maxima)', rnames,
                                 index=rnames.index(cur) if cur in rnames else 0, key='fl_round')
    code = _pick_model(D.all_models(), 'fl_model')
    st.session_state['model'] = code
    v = _frequency(code, rname, _hw_stamp())
    st.markdown(f"**{code}** (Series {v['series'] or '–'}): **{v['state'].capitalize()} Model**, the shipped maps "
                f"manifest says *{v['manifest_state'] or 'not in it'}*; {len(v['readings'])} Frequency log readings.",
                help='Unsupported: no map. Supported: a map, shadow mode. Steerable: a map with the minimum and maximum '
                     'verified, mode on allowed (ADR-0011 decision 13). The state is computed from the limits of the '
                     'chosen round and whether custom_components/wp_optimizer/maps/manifest.json has a map.')
    if v['proposal']:
        st.caption(f"Proposal of {v['proposal']['date']} (frequency_log/{v['series']}.yaml): {v['proposal']['note']}")
    df = pd.DataFrame(v['rows'])
    if df.empty:
        st.info(f'{code} has no frequency limits (no Verified limit, no Proposal, no Fitted maximum).')
    else:
        f = _fig2(f'{code}: frequency limits per outdoor temperature', 'Hz', 'outdoor °C', height=440)
        symbols = {'verified': 'circle', 'proposal': 'circle-open', 'fitted': 'x'}
        for k, name, color in (('max_hz', 'maximum', '#ef4444'), ('min_hz', 'minimum', '#3b82f6'),
                               ('min_stable_hz', 'minimum stable', '#10b981')):
            g = df.dropna(subset=[k])
            if g.empty:
                continue
            f.add_trace(go.Scatter(x=g['outdoor_c'], y=g[k], mode='lines+markers', name=name,
                                   line=dict(width=1.5, color=color, shape='hv'),
                                   marker=dict(size=9, color=color, symbol=[symbols.get(o, 'square') for o in g[f'{k}_kind']]),
                                   customdata=g[[f'{k}_origin']].values,
                                   hovertemplate='%{x:g} °C: %{y:g} Hz, %{customdata[0]}<extra>' + name + '</extra>'))
        st_df = pd.DataFrame(v['steps'])
        if not st_df.empty:
            known = st_df.dropna(subset=['max_hz'])
            for _, s_ in known.iterrows():
                f.add_hline(y=float(s_['max_hz']), line=dict(width=1, dash='dot', color='gray'),
                            annotation_text=f"step up to {'+∞' if s_['up_to_c'] is None else format(s_['up_to_c'], 'g')} °C "
                                            f"({s_['kind'] or '?'})", annotation_position='top left')
        rd = pd.DataFrame(v['readings'])
        if not rd.empty:
            rd = rd.dropna(subset=['hz', 'outdoor_c'])
            for kind_, g in rd.groupby('kind'):
                f.add_trace(go.Scatter(x=g['outdoor_c'], y=g['hz'], mode='markers', name=f'reading: {kind_}',
                                       marker=dict(size=7, symbol='diamond', opacity=0.75),
                                       customdata=g[['status', 'round', 'source']].values,
                                       hovertemplate='%{x:g} °C: %{y:g} Hz (%{customdata[0]}, %{customdata[1]})<br>'
                                                     '%{customdata[2]}<extra>' + str(kind_) + '</extra>'))
        f.update_layout(showlegend=True)
        st.plotly_chart(f, width='stretch', theme='streamlit')
        st.caption('Markers: filled = verified, open = proposal, × = fitted. Dotted: frequency_max_steps (a maximum up '
                   'to that outdoor temperature). Diamonds: log readings with an outdoor temperature.')
        cols_map = {'outdoor_c': 'Outdoor °C', 'min_hz': 'Min Hz', 'min_hz_origin': 'Min origin',
                    'max_hz': 'Max Hz', 'max_hz_origin': 'Max origin', 'min_stable_hz': 'Min stable Hz',
                    'min_stable_hz_origin': 'Min stable origin'}
        _table(df[list(cols_map)].rename(columns=cols_map), hide_index=True)
        if v['steps']:
            st.subheader('Maximum steps')
            _table(pd.DataFrame(v['steps']).rename(columns={'up_to_c': 'Up to °C', 'max_hz': 'Max Hz',
                                                            'origin': 'Origin', 'kind': 'Kind'}), hide_index=True)
    st.subheader('Frequency log readings')
    if v['readings']:
        rd = pd.DataFrame(v['readings'])
        rd['round note'] = rd['round'].map(lambda r: (v['rounds'].get(r) or '')[:120])
        _table(rd.rename(columns={'kind': 'Kind', 'hz': 'Hz', 'outdoor_c': 'Outdoor °C', 'water_c': 'Water °C',
                                  'status': 'Status', 'round': 'Round', 'source': 'Source', 'who': 'Who',
                                  'date': 'Date', 'summary': 'Summary', 'size_kw': 'kW', 'model': 'Model'}),
               hide_index=True)
    else:
        st.caption(f'No reading of {code} in frequency_log/{v["series"]}.yaml. Accepted Frequency reports join the log '
                   'as research rounds (ADR-0011 decision 5) and show here.')

# ------------------------------------------------------------------------------------------------------ Map slices
elif view == 'Map slices':
    st.header('Map slices')
    st.caption('COP and heat at the maximum and at the minimum frequency against the outdoor temperature, at a few flow '
               'temperatures (water ΔT 5 K, less where that would take less than the Series\' minimum flow; the test '
               'humidity). A round or set is solved from its parameter set as '
               'build_maps solves a map cell (COP cap and current limit included, no interpolation); a development '
               'map is read with the integration\'s lookup. Frequency limits: '
               '`limits.resolve` for the round (a study set: the current round\'s), a development map: its header. '
               'Outside the Series\' operating range: no value.')
    srcs = _map_source_list()
    if not srcs:
        st.info('Choose at least one round or study set in the sidebar, or build a development map.')
        _dev_map_hint()
        st.stop()
    slabel = {s['key']: s['label'] for s in srcs}
    src_key = st.sidebar.selectbox('Round, set or development maps', [s['key'] for s in srcs],
                                   format_func=slabel.get, key='sl_src')
    code = _pick_model(_source_models(src_key, _stamp()), 'sl_model')
    if not code:
        st.info('This source covers no Model.')
        st.stop()
    st.session_state['model'] = code
    flows = st.multiselect('Flow temperatures °C', D.GRID_FLOW, default=[35.0, 45.0, 55.0],
                           format_func=lambda v: f'{v:g}')
    over_kind = st.radio('Overlay', ['None', 'Another round, set or map', 'Another Model'], horizontal=True)
    over = None
    if over_kind == 'Another round, set or map':
        others = [s['key'] for s in srcs if s['key'] != src_key and code in _source_models(s['key'], _stamp())]
        if others:
            over = (st.selectbox('Overlaid source', others, format_func=slabel.get), code)
        else:
            st.info(f'No other chosen round, set or development map covers {code}.')
    elif over_kind == 'Another Model':
        others = [m for m in _source_models(src_key, _stamp()) if m != code]
        if others:
            over = (src_key, st.selectbox('Overlaid Model', others))
    layers = [(src_key, code, 'solid')] + ([(over[0], over[1], 'dash')] if over else [])
    grids = []
    with st.spinner('Solving the slices (cached after the first time)…'):
        for k, c, dash in layers:
            g = grid_cached(c, k)
            if g.get('error'):
                st.warning(f'{slabel.get(k, k)} {c}: {g["error"]}')
                continue
            grids.append((k, c, dash, pd.DataFrame(g['rows']), g))
    if not grids or not flows:
        st.stop()
    at = st.radio('COP at', ['the maximum frequency', 'the minimum frequency'], horizontal=True)
    tag = 'max' if at.startswith('the max') else 'min'
    panels = ((f'COP at the {"maximum" if tag == "max" else "minimum"} frequency', f'cop_{tag}', 'COP'),
              ('Heat at the maximum frequency (the capacity)', 'heat_max_kw', 'heat kW'),
              ('Heat at the minimum frequency', 'heat_min_kw', 'heat kW'))
    flows = sorted(flows)
    top = st.container()
    cols = [top] + list(st.columns(2))
    for col, (title, val, ytitle) in zip(cols, panels):
        f = _fig2(title, ytitle, 'outdoor °C')
        n = 0
        for k, c, dash, gdf, _g in grids:
            for tw in flows:
                g = gdf[gdf['flow_c'] == tw].sort_values('outdoor_c')
                name = f'{tw:g} °C' + (f' · {slabel.get(k, k)} {c}' if len(grids) > 1 else '')
                f.add_trace(go.Scatter(x=g['outdoor_c'], y=g[val], mode='lines', name=name,
                                       line=dict(width=1.5, dash=dash, color=_flow_color(tw, flows)), connectgaps=False,
                                       hovertemplate='%{x:g} °C: %{y:.3g}<extra>' + name + '</extra>'))
                n += 1
        f.update_layout(showlegend=n >= 2)
        col.plotly_chart(f, width='stretch', theme='streamlit')
    for k, c, dash, _gdf, g in grids:
        st.caption(f'{"Solid" if dash == "solid" else "Dashed"}: {slabel.get(k, k)} {c}, {g["basis"]}; limits from '
                   f'{g["limits_basis"]}.')
    with st.expander('The values'):
        k, c, _d, gdf, _g = grids[0]
        t = gdf[gdf['flow_c'].isin(flows)].rename(columns={
            'outdoor_c': 'Outdoor °C', 'flow_c': 'Flow °C', 'min_hz': 'Min Hz', 'max_hz': 'Max Hz',
            'heat_max_kw': 'Heat at max kW', 'cop_max': 'COP at max', 'heat_min_kw': 'Heat at min kW',
            'cop_min': 'COP at min', 'elec_max_kw': 'Electricity at max kW', 'elec_min_kw': 'Electricity at min kW',
            'in_range': 'In range'})
        _table(t, hide_index=True)
    _dev_map_hint()

# ------------------------------------------------------------------------------------------------------ Map difference
elif view == 'Map difference':
    st.header('Map difference')
    st.caption('Two rounds, study sets or development maps of one Model: B − A over outdoor × flow temperature, at the '
               'maximum or the minimum frequency of each (as in Map slices), and a summary across every Model both '
               'cover. The rounds\' variants appear here once a round holds them.')
    srcs = _map_source_list()
    rounds_n = len([s for s in _map_sources(_stamp()) if s['kind'] == 'round'])
    if len(srcs) < 2:
        st.info(f'Only {len(srcs)} source chosen. A difference needs two: a second Fit round (only '
                f'{rounds_n} round{"s" if rounds_n != 1 else ""} so far), a study set (sidebar) or a development map.')
        _dev_map_hint()
        st.stop()
    if rounds_n < 2:
        st.caption('Only one Fit round exists so far: compare it with a study set (sidebar) or a development map.')
    slabel = {s['key']: s['label'] for s in srcs}
    skeys = [s['key'] for s in srcs]
    ka = st.sidebar.selectbox('A', skeys, format_func=slabel.get, key='df_a')
    kb = st.sidebar.selectbox('B', [k for k in skeys if k != ka], format_func=slabel.get, key='df_b')
    common = sorted(set(_source_models(ka, _stamp())) & set(_source_models(kb, _stamp())))
    if not common:
        st.info(f'{slabel[ka]} and {slabel[kb]} have no Model in common.')
        st.stop()
    code = _pick_model(common, 'df_model')
    st.session_state['model'] = code
    with st.spinner('Solving both maps (cached after the first time)…'):
        ga, gb = grid_cached(code, ka), grid_cached(code, kb)
    for k, g in ((ka, ga), (kb, gb)):
        if g.get('error'):
            st.warning(f'{slabel[k]}: {g["error"]}')
            st.stop()
    d = pd.DataFrame(D.grid_diff(ga, gb))
    what = st.radio('Quantity', ['ΔCOP at the maximum', 'ΔCOP at the minimum', 'Δheat at the maximum %',
                                 'Δheat at the minimum %'], horizontal=True)
    col = {'ΔCOP at the maximum': 'd_cop_max', 'ΔCOP at the minimum': 'd_cop_min',
           'Δheat at the maximum %': 'd_heat_max_pct', 'Δheat at the minimum %': 'd_heat_min_pct'}[what]
    z = d.pivot_table(index='flow_c', columns='outdoor_c', values=col, aggfunc='first', dropna=False)
    lim = float(z.abs().max().max()) if z.notna().any().any() else 1.0
    f = _fig(f'{code}: {what}, {slabel[kb]} − {slabel[ka]}', 'flow °C', 'outdoor °C')
    f.add_trace(go.Heatmap(x=list(z.columns), y=list(z.index), z=z.values, colorscale='RdBu', zmid=0,
                           zmin=-lim or -1, zmax=lim or 1, colorbar=dict(title=what.split(' ')[0], thickness=12),
                           hovertemplate='%{x:g} °C outdoor, %{y:g} °C flow: %{z:.3g}<extra></extra>'))
    f.update_layout(height=420, showlegend=False)
    st.plotly_chart(f, width='stretch', theme='streamlit')
    st.caption(f'A: {ga["basis"]} (limits: {ga["limits_basis"]}). B: {gb["basis"]} (limits: {gb["limits_basis"]}). '
               'Blue: B higher; red: B lower. Empty: outside the operating range or no value in one of them.')

    st.subheader('All Models')
    st.caption('Per Model both cover: the largest and the mean |ΔCOP| over the grid, the largest |Δheat| at the '
               'maximum, and the change of the weather-weighted score (B − A, points; a development map is scored '
               'with the set it was built from).')
    if st.button(f'Compute for the {len(common)} Models (a few seconds per Model and source the first time)'):
        with st.spinner('Solving every Model…'):
            srows = D.diff_summary(ka, kb, common, grid=grid_cached, score=score_cached)
        sdf = pd.DataFrame(srows).rename(columns={
            'model': 'Model', 'max_abs_dcop_max': 'max |ΔCOP| at max', 'mean_abs_dcop_max': 'mean |ΔCOP| at max',
            'max_abs_dcop_min': 'max |ΔCOP| at min', 'mean_abs_dcop_min': 'mean |ΔCOP| at min',
            'max_abs_dheat_max_pct': 'max |Δheat| at max %', 'weighted_a': 'Weather-weighted % A',
            'weighted_b': 'Weather-weighted % B', 'd_weighted': 'Δ weighted', 'cells': 'Cells', 'note': 'Note'})
        _table(sdf, hide_index=True)
    _dev_map_hint()
