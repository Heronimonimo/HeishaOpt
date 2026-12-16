"""HeishaOpt model-build dashboard (ADR-0011 decision 16): read-only, local.

    pip install -r requirements-dashboard.txt
    streamlit run tools/modelbuild/dashboard/app.py

Views: Scores (KEYMARK, Panasonic and weather-weighted table-electricity error per Model across rounds and study sets,
with the change against the current round) and Parameters (each fitted parameter of a Series across rounds and sets,
with its bounds). The data come from data.py; the only file written is the score cache under the git-ignored
tools/modelbuild/.cache/dashboard/.
"""
from __future__ import annotations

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
view = st.sidebar.radio('View', ['Scores', 'Parameters'])

if not keys:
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
else:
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
