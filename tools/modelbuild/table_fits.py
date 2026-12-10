"""Bronze: the table-only fits per Model and whether they ship (docs/support-levels.md). Reads the results of a table-fit round
(start_values --tables --holdout, e.g. rounds HT3, TF1), keeps per label the chosen job and per Model its held-out table
scores, and writes config/table_fits.yaml (committed; support.py reads it). Shipping rule (owner's decision, 10 Dec
2026: every Model with a table runs on a fitted model; the raw table stays only where a fit genuinely fails): a label's
table fit ships when, on the common held-out table points (the same split of every source, ALL temperatures, pooled
over the label's Models), it beats the raw reference table as the integration runs it (start_values: common_holdout,
tables.raw_residual_pct), solves every held-out point, and is not rejected as physically implausible (--reject, e.g. a
parameter at a non-physical bound; at_bounds lists every parameter at a bound for that check). Like for like (10 Dec
2026): the fit is scored as the integration predicts a table point, the steady cycle at the rating humidity plus the
integration's own defrost cost there (tables.with_rating), the raw table as it is (its values contain the defrosts);
results scored before that (no 'all' pool) are decided on the points above 2 °C as then. The mean held-out error
bar (holdout_max_pct) is recorded as information. Passing Models are written as per-Model entries of the fitted model
(--ship); Models of a Series the fitted model covers with live data are never touched (live fits take precedence).

    python -m tools.modelbuild.table_fits --run 48380768532 --pick H=HT-H-P-d0 results/*.json --write [--ship]
        [--keep H,H5,TCH,TCH16] [--reject HS=coil at the upper bound]

--pick names the job per label (default: the job with the lowest pooled common held-out error of that label); --keep
keeps the entries of labels not in these results from the current table_fits.yaml (e.g. the H family of round HT3).
"""
from __future__ import annotations

import argparse
import re
import datetime as dt
import json
import os

from . import core
from .units import LABEL_HW, SERIES

HERE = os.path.dirname(__file__)
OUT = os.path.join(HERE, 'config', 'table_fits.yaml')
BASE = os.path.join(HERE, 'config', 'base.yaml')
FM = os.path.join(HERE, '..', '..', 'custom_components', 'wp_optimizer', 'hardware', 'fitted_model.yaml')


def _parse(path: str) -> dict:
    with open(path, encoding='utf-8') as f:
        return core.load_module('config').parse(f.read())


def bar() -> float:
    lv = _parse(BASE).get('levels') or {}
    return float(lv.get('table_holdout_max_pct', lv.get('silver_holdout_max_pct', 5.0)))


def load() -> dict:
    return _parse(OUT) if os.path.exists(OUT) else {}


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _pooled_err(d: dict) -> float:
    """A job's error for choosing: the pooled common held-out error (unsolved points as 100 %), else (older results)
    the mean held-out error of its Models."""
    w = _pool(d)
    if w and w.get('fit_abs_pct') is not None:
        n = w['n_common'] + w['fit_unsolved']
        return (w['fit_abs_pct'] * w['n_common'] + 100.0 * w['fit_unsolved']) / max(1, n)
    h = d.get('table_scores_holdout') or {}
    return _mean([(v['abs_pct'] if v.get('abs_pct') is not None and not v.get('unsolved') else 100.0)
                  for v in h.values()]) or 1e9


def _pool(d: dict) -> dict | None:
    """The pooled common held-out scores the rule uses: all points (like-for-like results), else above 2 °C."""
    pooled = (d.get('common_holdout') or {}).get('pooled') or {}
    return pooled.get('all') or pooled.get('warm')


IMPLAUSIBLE_AT_BOUND = ('compressor_efficiency',)   # a fit with one of these at a bound is not physically sane
# (the compressor efficiency's bounds 0.6-0.98 are the plausible range; other bounds are flagged, not refused)


def implausible(d: dict) -> list[str]:
    return [k for k in d.get('at_bounds') or [] if k in IMPLAUSIBLE_AT_BOUND]


def choose(docs: dict[str, dict], pick: dict[str, str]) -> dict[str, tuple[str, dict]]:
    """Per label: (job, result) as picked, else the lowest pooled common held-out error."""
    by: dict[str, list] = {}
    for job, d in docs.items():
        by.setdefault(d['label'], []).append((job, d))
    out = {}
    for label, lst in by.items():
        if label in pick:
            lst = [x for x in lst if x[0] == pick[label]] or lst
        # only jobs that saw every table source (a failed HP KEYMARK fetch leaves a smaller common set)
        most = max(len(x[1].get('sources_available') or []) for x in lst)
        lst = [x for x in lst if len(x[1].get('sources_available') or []) == most]
        lst = [x for x in lst if not implausible(x[1])] or lst    # physically sane jobs first
        out[label] = min(lst, key=lambda x: _pooled_err(x[1]))
    return out


def decide(d: dict, reject: str | None = None) -> tuple[bool, str]:
    """(ships, why) for a label's chosen job (the module doc's rule)."""
    if reject:
        return False, f'rejected: {reject}'
    if implausible(d):
        return False, f"not physically sane: {', '.join(implausible(d))} at its bound in every job of the label"
    w = _pool(d)
    where = ('held-out points, all temperatures, defrosts like for like'
             if ((d.get('common_holdout') or {}).get('pooled') or {}).get('all') else 'held-out points above 2 °C')
    unsolved = sum((v.get('unsolved') or 0) for v in (d.get('table_scores_holdout') or {}).values())
    if not w or w.get('fit_abs_pct') is None:          # older results without the raw comparison: the old bar
        return None, 'no raw-table comparison in this result'
    if w['fit_unsolved'] or unsolved:
        return False, f"{w['fit_unsolved'] or unsolved} held-out point(s) not solved by the fit"
    if w['raw_abs_pct'] is None or w['fit_abs_pct'] < w['raw_abs_pct']:
        return True, (f"fit {w['fit_abs_pct']} % vs raw table {w['raw_abs_pct']} % on {w['n_common']} common "
                      f"{where} (Series defaults {w['start_abs_pct']} %)")
    return False, (f"raw table better: fit {w['fit_abs_pct']} % vs raw table {w['raw_abs_pct']} % on "
                   f"{w['n_common']} common {where}")


def evaluate(chosen: dict, run: str, limit: float, reject: dict | None = None) -> dict:
    res = {'decided': dt.date.today().isoformat(), 'run': run, 'holdout_max_pct': limit, 'labels': {}}
    reject = reject or {}
    for label, (job, d) in sorted(chosen.items()):
        ships, why = decide(d, reject.get(label))
        ch = d.get('common_holdout') or {}
        models = {}
        for m in SERIES[label]['models']:
            h = (d.get('table_scores_holdout') or {}).get(m) or {}
            f = (d.get('table_scores_fitted') or {}).get(m) or {}
            if ships is None:                               # older results: the held-out bar per Model
                ok = h.get('abs_pct') is not None and h.get('abs_pct') <= limit and not h.get('unsolved')
            else:
                ok = ships
            models[m] = {'holdout_abs_pct': h.get('abs_pct'), 'holdout_bias_pct': h.get('bias_pct'),
                         'holdout_n': h.get('n'), 'unsolved': (h.get('unsolved') or 0) + (f.get('unsolved') or 0),
                         'fitted_abs_pct': f.get('abs_pct'),
                         'common_all_fit_abs_pct': ((ch.get('fit_all') or {}).get(m) or {}).get('abs_pct'),
                         'common_all_raw_abs_pct': ((ch.get('raw_all') or {}).get(m) or {}).get('abs_pct'),
                         'common_fit_abs_pct': ((ch.get('fit') or {}).get(m) or {}).get('abs_pct'),
                         'common_raw_abs_pct': ((ch.get('raw') or {}).get(m) or {}).get('abs_pct'),
                         'common_n': ((ch.get('fit') or {}).get(m) or {}).get('n'),
                         'passed': bool(ok)}
        w = (ch.get('pooled') or {}).get('warm') or {}
        c = (ch.get('pooled') or {}).get('cold') or {}
        al = (ch.get('pooled') or {}).get('all') or {}
        runs = dict(x.split('=', 1) for x in run.split(',') if '=' in x)   # "TF2=id,TF3=id": per round (job prefix)
        res['labels'][label] = {'hw': LABEL_HW.get(label, label), 'job': job,
                                'run': runs.get(job.split('-')[0], run) if runs else run, 'sources': d.get('tables_fitted') or [],
                                'set': d.get('set') or '', 'at_bounds': d.get('at_bounds') or [],
                                'decision': why, 'pooled_n': w.get('n_common'), 'pooled_fit_abs_pct': w.get('fit_abs_pct'),
                                'pooled_raw_abs_pct': w.get('raw_abs_pct'), 'pooled_start_abs_pct': w.get('start_abs_pct'),
                                'pooled_cold_fit_abs_pct': c.get('fit_abs_pct'),
                                'pooled_cold_raw_abs_pct': c.get('raw_abs_pct'), 'pooled_cold_n': c.get('n_common'),
                                'pooled_all_n': al.get('n_common'), 'pooled_all_fit_abs_pct': al.get('fit_abs_pct'),
                                'pooled_all_raw_abs_pct': al.get('raw_abs_pct'),
                                'defrost': ch.get('defrost') or 'none (steady model vs the integrated table)',
                                'models': models,
                                'params': d.get('params') or {}}
    return res


def merge_kept(res: dict, keep: list[str]) -> dict:
    """Keep these labels' entries of the current table_fits.yaml (fitted in an earlier round) next to the new ones."""
    doc = load()
    old = doc.get('labels') or {}
    for label in keep:
        if label in old and label not in res['labels']:
            res['labels'][label] = {'run': str(doc.get('run') or ''), **old[label], 'kept': True}
    return res


def _q(s) -> str:
    return '"' + str(s).replace('\\', '/').replace('"', "'") + '"'


def _v(x) -> str:
    if x is None:
        return 'null'
    if isinstance(x, bool):
        return 'true' if x else 'false'
    return _q(x) if isinstance(x, str) else str(x)


def to_yaml(res: dict) -> str:
    L = ['# Generated by tools/modelbuild/table_fits.py (Bronze: table-only fits per Model, held-out table points); do not',
         '# edit. support.py reads it.', f'decided: {_q(res["decided"])}', f'run: {_q(res["run"])}',
         f'holdout_max_pct: {res["holdout_max_pct"]}', 'labels:']
    for label, r in res['labels'].items():
        L += [f'  {label}:', f'    hw: {_q(r["hw"])}', f'    job: {_q(r["job"])}',
              f'    sources: [{", ".join(_q(x) for x in r["sources"])}]', f'    set: {_q(r["set"])}',
              f'    at_bounds: [{", ".join(_q(x) for x in r["at_bounds"])}]']
        for k in ('decision', 'run', 'defrost', 'pooled_all_n', 'pooled_all_fit_abs_pct', 'pooled_all_raw_abs_pct',
                  'pooled_n', 'pooled_fit_abs_pct', 'pooled_raw_abs_pct', 'pooled_start_abs_pct',
                  'pooled_cold_n', 'pooled_cold_fit_abs_pct', 'pooled_cold_raw_abs_pct'):
            if k in r:
                L.append(f'    {k}: {_v(r[k])}')
        L.append('    models:')
        for m, v in r['models'].items():
            L.append(f'      {m}:')
            L += [f'        {k}: {_v(x)}' for k, x in v.items()]
    return '\n'.join(L) + '\n'


def ship(res: dict) -> list[str]:
    """Write the passing Models' table-fit parameters as per-Model entries of the fitted model (only the values that
    differ from the shared set and are not hardware constants). Returns the Models shipped."""
    RF = core.load()[0]
    HC = core.load_module('hardware_config')
    HC.register_all()
    with open(FM, encoding='utf-8') as f:
        text = f.read()
    fm = core.load_module('config').parse(text)
    shared = {**RF.defaults(), **(fm.get('parameters') or {})}
    per = dict(fm.get('per_hardware') or {})
    S = HC.load_series()
    live = {s for s in (fm.get('series') or []) if s not in (fm.get('table_series') or [])}
    shipped = []
    for label, r in res['labels'].items():
        sid = r['hw'] if r['hw'] in S else (RF.SERIES_OF.get(r['hw']) or r['hw'])
        if r.get('kept') or sid in live:   # an earlier round's entries stay; live-data Series are never touched
            continue
        for m, v in r['models'].items():
            if not v['passed']:
                per.pop(m, None)
                continue
            const = {**RF.HARDWARE.get(sid, {}), **RF.HARDWARE.get(r['hw'], {}), **RF.HARDWARE.get(m, {})}
            base = {**shared, **(per.get(sid) or {})}       # what the Model gets without its own entries
            per[m] = {k: round(float(x), 6) for k, x in r['params'].items()
                      if k in RF.PARAMS and k not in const and isinstance(x, (int, float))
                      and abs(float(x) - float(base.get(k, x))) > 1e-9}
            shipped.append(m)
    i = text.index('per_hardware:')
    block = ['per_hardware:' + ('' if per else ' null')]
    for hw, entries in per.items():
        block.append(f'  {hw}:' + ('' if entries else ' {}'))
        block += [f'    {k}: {x}' for k, x in entries.items()]
    j = text.find('\n', i)
    k = j
    while k != -1 and k + 1 < len(text) and text[k + 1] in ' \t':   # the old block's indented lines
        k = text.find('\n', k + 1)
    rest = text[k + 1:] if k != -1 else ''
    text = text[:i] + '\n'.join(block) + '\n' + rest
    # The fitted model covers a Series (hardware_config.FittedModel.for_model) only when it is listed: a table-fitted
    # Series joins when every one of its Models passed and leaves again when one fails (its Models then use the
    # reference tables). table_series records which listed Series came from tables (live-data Series are never touched).
    series, tser = list(fm.get('series') or []), list(fm.get('table_series') or [])
    for label, r in res['labels'].items():
        sid = r['hw'] if r['hw'] in HC.load_series() else None
        if not sid or (sid in series and sid not in tser):
            continue
        ok = bool(r['models']) and all(v['passed'] for v in r['models'].values())
        if ok and sid not in series:
            series.append(sid)
            tser.append(sid)
        elif not ok and sid in tser:
            series.remove(sid)
            tser.remove(sid)
    lst = lambda xs: '[' + ', '.join(f'"{x}"' for x in xs) + ']'
    text = re.sub(r'^table_series: .*\n', '', text, flags=re.M)
    text = re.sub(r'^series: .*$', 'series: ' + lst(series) + '\ntable_series: ' + lst(tser), text, count=1, flags=re.M)
    with open(FM, 'w', encoding='utf-8') as f:
        f.write(text)
    return shipped


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('results', nargs='+', help='result json files of a table-fit round')
    ap.add_argument('--run', default='', help='the run id, or ROUND=id,... when the results come from several rounds')
    ap.add_argument('--pick', default='', help='label=job,...')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--ship', action='store_true', help='also write the passing Models into the fitted model')
    ap.add_argument('--keep', default='', help='labels whose current table_fits.yaml entries stay (not in these results)')
    ap.add_argument('--reject', action='append', default=[], help='label=why: not shipped (physically implausible)')
    ap.add_argument('--rescore', default='', help='score every result again on the complete common held-out set, HP '
                    'KEYMARK fetched into this cache directory (start_values.rescore; never committed)')
    a = ap.parse_args(argv)
    docs = {}
    for path in a.results:
        with open(path) as f:
            d = json.load(f)
        if d.get('stage') == 'tables':
            if a.rescore:
                from .start_values import rescore
                d = rescore(d, a.rescore)
            docs[os.path.basename(path)[:-5].split('_stage2_')[-1]] = d
    pick = dict(x.split('=') for x in a.pick.split(',') if x)
    reject = dict(x.split('=', 1) for x in a.reject)
    res = merge_kept(evaluate(choose(docs, pick), a.run, bar(), reject), [x for x in a.keep.split(',') if x])
    for label, r in res['labels'].items():
        print(label, r['job'], r.get('decision'), 'at bounds', r['at_bounds'],
              {m: (v['holdout_abs_pct'], v['passed']) for m, v in r['models'].items()})
    if a.write:
        with open(OUT, 'w', encoding='utf-8') as f:
            f.write(to_yaml(res))
        print('wrote', os.path.relpath(OUT))
        if a.ship:
            print('shipped:', ship(res))
        from . import support
        support.main(['--write'])


if __name__ == '__main__':
    main()
