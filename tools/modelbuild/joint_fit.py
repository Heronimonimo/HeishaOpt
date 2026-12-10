"""Stage 2: refine the series model on public monitoring data with class-2 heat meters (heatpumpmonitor.org, CC BY 4.0).
No compressor frequency in that data: per row it is inferred from the measured electricity with the current model, then
the model is fitted on the heat at that frequency; the two alternate (outer iterations). Pooled over the series' units
(the series model) and, with --per-unit, per unit (the unit-to-unit spread).

    python -m tools.modelbuild.joint_fit J --cache tools/modelbuild/cache [--per-unit] [--rows 400] [--outer 3]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics as S
import time
from concurrent.futures import ProcessPoolExecutor

from . import registry as REG, core, keymark as KM, oem_data as oem, resid as RESIDM
from .units import LABEL_HW, SERIES

HW_FREE: dict = {}                    # --multi: 'name@series' → bounds (per hardware type)
FREE = {'compressor_efficiency': (0.6, 0.98), 'efficiency_speed_curvature': (0.0, 0.6), 'efficiency_ratio_slope': (-0.3, 0.3), 'compressor_leakage_share': (0.0, 0.5), 'coil_ua_kw_per_k': (0.3, 3.0), 'plate_hex_water_ua_kw_per_k': (2.0, 20.0),
        'compressor_shell_loss_kw_per_k': (0.0, 0.02), 'reversing_valve_exchange_kw_per_k': (0.0, 0.02)}


OPTS = {'newton': False, 'direct': False}
Q_REL = 0.03                          # --direct: the heat's relative sigma (class-2 meter + 1-minute noise)
VAL_ROWS = 5000
HUBER = 0.0                           # --huber k: residuals beyond k sigma count linearly (robust to transients)


SU = {'clock': 'run', 'rel': False}                 # --startup-clock: the start-up deficit's clock: minutes running, or also since a defrost


def startup_kw(p: dict, row: dict, q: float = 1.0) -> float:
    """The heat still missing after a start (startup_heat_deficit_kw · e^(−t/τ)), t the minutes since the compressor
    started ('run'; with --startup-rel the share of the model heat q instead of kW), with --startup-clock defrost the minutes since the start or the last defrost, whichever is later."""
    a = p.get('startup_heat_deficit_kw', 0.0)
    t = row.get('run')
    if a <= 0 or t is None:
        return 0.0
    if SU['clock'] == 'defrost' and row.get('dfr_since') is not None:
        t = min(t, row['dfr_since'])
    return a * math.exp(-t / max(1.0, p.get('startup_time_constant_min', 15.0))) * (q if SU['rel'] else 1.0)


def _direct_part(RF, FIT, p, rows, n, opts):
    """--direct residuals: the heat error along the line of equal measured power. Per row (slopes from the round's
    start, rows' sP, sQ): q(f) − sQ/sP·(P(f) − P_meas) − q_meas, i.e. the heat at the frequency that matches the
    measured electricity (to first order; exact as the rounds converge)."""
    import math as _m
    out = []
    p0 = p
    for row in rows:
        p = RF.for_hw(p0, row.get('hw'))
        try:
            pt = RF.heating(p, row['f'], row['inlet'], row['lpm'], row['out'], row.get('rh'), None)
            if pt.power_kw <= 0 or pt.heat_kw <= 0:
                raise ValueError('cycle collapsed')
        except (OverflowError, ValueError, ZeroDivisionError):   # the cycle left its range at these parameters: a large,
            out.append(10.0 * _m.sqrt(row.get('_w', 1.0) / n))   # bounded residual instead of failing the whole fit
            continue
        dP = pt.power_kw + FIT.pump_kw(row['lpm']) - row['pel']
        q = pt.heat_kw - row['sQ'] / row['sP'] * dP if row['sP'] > 1e-6 else pt.heat_kw
        q *= opts.factor(p0, row)                            # the unit's Unit heat factor: measured heat = model heat × factor
        q += p.get('delta_t_sensor_offset_k', 0.0) * row['lpm'] * RF.CW             # the meter's ΔT offset (K): reads flow × (ΔT + dto)
        q -= startup_kw(p, row, q)                              # the heat still missing after a start (0 unless freed)
        r = (q - row['q']) / (Q_REL * max(0.3, row['q']))
        k = _W.get('huber', HUBER)
        if k > 0 and abs(r) > k:                             # Huber: r² → 2k|r| − k² beyond k
            r = _m.copysign(_m.sqrt(2 * k * abs(r) - k * k), r)
        out.append(r * _m.sqrt(row.get('_w', 1.0) / n))
    return out


HZ_FLOOR = None                       # the series' minimum compressor frequency: series.py 'hz_min' (J: 19.5); no default
FLOOR_BAND = 0.025                    # dead band on ln(heat): ≈ the heat between 19 and 20 Hz
FLOOR = {'sigma': 0.0, 'air': 7.0, 'rows': {}}   # --hz-floor sigma (0 = off), --hz-floor-air °C; rows per unit factor key


def floor_rows(raw, air_min, n=150):
    """Rows where a unit runs at its minimum frequency: steady rows in mild weather (demand below the minimum
    modulation), the lower band of their heat (10th-35th percentile: drops start-up / transient lows)."""
    mild = sorted((r for r in raw if r.get('out') is not None and r['out'] >= air_min and r['q'] > 0.3), key=lambda r: r['q'])
    if len(mild) < 40:
        return []
    band = mild[int(0.10 * len(mild)):int(0.35 * len(mild))]
    return band[::max(1, len(band) // n)]


def floor_ratio(RF, p, rows, fkey):
    """Mean ln(true heat / model heat at HZ_FLOOR) over a unit's floor rows (true heat = metered ÷ the Unit heat factor)."""
    import math as _m
    uf = p.get(fkey, 1.0)
    v = []
    for r in rows:
        qm = RF.heating(p, HZ_FLOOR, r['retT'], r['lpm'], r['out'], r.get('rh'), None).heat_kw
        if qm > 0:
            v.append(_m.log(r['q'] / uf / qm))
    return sum(v) / len(v) if v else 0.0


def _floor_part(RF, p):
    """One residual per unit: its floor heat should be the model heat at 19-20 Hz (dead band ±FLOOR_BAND)."""
    out = []
    for fkey, rows in FLOOR['rows'].items():
        m = floor_ratio(RF, p, rows, fkey)
        d = max(0.0, abs(m) - FLOOR_BAND)
        out.append((d if m > 0 else -d) / FLOOR['sigma'])
    return out


def _add_slopes(RF, FIT, p0, rows):
    for row in rows:
        p = RF.for_hw(p0, row.get('hw'))
        a = RF.heating(p, row['f'], row['inlet'], row['lpm'], row['out'], row.get('rh'), None)
        b = RF.heating(p, row['f'] + 1.0, row['inlet'], row['lpm'], row['out'], row.get('rh'), None)
        row['sP'], row['sQ'] = b.power_kw - a.power_kw, b.heat_kw - a.heat_kw


def _direct_rows(p, rows, opts):
    """FitOptions.row_residuals for --direct: the heat residuals along the line of equal power (in the worker pool when
    these are the round's rows), plus the --hz-floor residuals."""
    RF, FIT = _MODS[0], _MODS[1]
    n = max(1, len(rows))
    if _PAR['pool'] is not None and rows is _PAR['rows']:
        parts = _PAR['pool'].map(_w_direct, [(p, ci, n) for ci in range(len(_W['chunks_parent']))])
        mid = [v for part in parts for v in part]
    else:
        mid = _direct_part(RF, FIT, p, rows, n, opts)
    if FLOOR['sigma'] > 0 and FLOOR['rows']:
        mid = mid + _floor_part(RF, p)
    return mid


def _w_direct(args):
    p, ci, n = args
    return _direct_part(_W['RF'], _W['FIT'], p, _W['chunks'][ci], n, _W['opts'])   # set by main before the fits (inherited by forked workers)
UNIT_OF: dict[float, str] = {}       # row ts (made unique per unit) → 'u<id>': the group of the unit's Unit heat factor


EDGE = {'share': 0.0, 'hz': 45.0, 'air': 0.0}           # --edge-weight: a guaranteed share of each unit's sample from the edges


def _is_edge(r):
    return r['f'] >= EDGE['hz'] or r['out'] < EDGE['air']


def _edge_candidates(raw, have, n, seed):
    """Raw rows likely at an edge (outdoor below EDGE air, or electricity in the unit's top 15 %: the frequency is
    inferred later), up to n, not already in the pool."""
    if not raw:
        return []
    pels = sorted(r['pel'] for r in raw)
    hi = pels[int(0.85 * (len(pels) - 1))]
    cand = [r for r in raw if id(r) not in have and (r['out'] < EDGE['air'] or r['pel'] >= hi)]
    rnd = random.Random(1000 + seed)
    return rnd.sample(cand, min(n, len(cand)))


def _edge_sample(FIT, rr, per, seed, extra=frozenset()):
    """per rows: EDGE share (when available) from the edge rows (>= EDGE hz or outdoor < EDGE air), the rest
    band-balanced from the ordinary pool (all rows but the added edge candidates `extra`, by ts), so the edges get at
    least the share and keep their natural part in the rest."""
    edge = [r for r in rr if _is_edge(r)]
    k = min(len(edge), int(EDGE['share'] * per))
    take = random.Random(2000 + seed).sample(edge, k) if k < len(edge) else edge
    got = {r['ts'] for r in take}
    rest = [r for r in rr if r['ts'] not in got and r['ts'] not in extra]
    left = per - len(take)
    return take + (FIT.sample_rows(rest, left, seed=3 + seed) if len(rest) > left else rest)


TABLE_FIT: dict = {}                  # --tables: {'panasonic': points, 'keymark': points, 'weight': w}
TABLE_HELD: dict = {}                 # --table-holdout: source → indices (into TABLE_ALL[source]) not fitted, scored apart
TB_DEFROST = 'table_defrost_loss_share'
RESID = {'on': False, 't0': 0.0, 'train_rows': 1500}   # --resid: residual analysis of the held-out rows (resid.py)
TABLE_ALL: dict = {}                  # every table source available (scored after the fit: the cross-check)
REPORT: dict = {}                     # sid → the units report (registry status and reason, window, rows, exclusions)
STRATA: dict = {}                     # --stratify: per Series {bin: (rows available, rows taken)} (in the result)
STRAT_BINS = ((-99, -7, '<-7'), (-7, -2, '-7..-2'), (-2, 2, '-2..2'), (2, 7, '2..7'), (7, 12, '7..12'), (12, 99, '>12'))


def _fill(groups, budget, rnd, power=0.0):
    """Water filling: each group a share of the budget ∝ its row count ** power (0: equal shares, 0.5: square-root
    allocation); a group with fewer rows than its share keeps all of them and the rest goes to the others in the same
    proportion. Returns the rows taken per group."""
    out, left = {}, budget
    gs = [k for k in groups if groups[k]]
    w = {k: len(groups[k]) ** power for k in gs}
    while gs:
        tot = sum(w[k] for k in gs)
        small = [k for k in gs if len(groups[k]) <= left * w[k] / tot]
        if not small:
            break
        for k in small:                                   # these keep all their rows
            out[k] = groups[k]
            left -= len(groups[k])
            gs.remove(k)
    tot = sum(w[k] for k in gs)
    shares = {k: int(left * w[k] / tot) for k in gs} if gs else {}
    for k in sorted(gs, key=lambda k: -w[k])[:left - sum(shares.values())]:   # the rounding remainder
        shares[k] += 1
    for k in gs:
        out[k] = rnd.sample(groups[k], min(len(groups[k]), shares[k]))
    return out


def stratified_rows(pool, budget, by_hz=False, seed=0, power=0.0):
    """The fit rows of one Series from all its units' rows ((unit, row) pairs): budget rows spread evenly over the
    outdoor-temperature bins (STRAT_BINS on the row's 'out', the fit's air temperature). Budget rule: every bin an equal
    share; a bin with fewer rows than its share keeps all of them and passes the rest on (sparse bins first), so the
    cold and warm regimes weigh about as much as the many mild hours. With by_hz the same inside each bin over the
    terciles of the electrical power (the frequency's proxy before it is inferred). power 0.5 ("soft"): a bin's share
    ∝ the square root of its row count instead of equal, so the mild bins keep more rows. Returns (rows, {bin: (n, taken)})."""
    import random
    rnd = random.Random(5000 + seed)
    bins = {name: [x for x in pool if lo <= x[1]['out'] < hi] for lo, hi, name in STRAT_BINS}
    per_bin = _fill(bins, budget, rnd, power)
    take, rep = [], {}
    for _, _, name in STRAT_BINS:
        got = per_bin.get(name, [])
        if by_hz and len(got) < len(bins[name]):             # a dense bin: resample over the power terciles
            xs = sorted(bins[name], key=lambda x: x[1]['pel'])
            n = len(xs)
            ters = {t: xs[t * n // 3:(t + 1) * n // 3] for t in range(3)}
            got = [x for g in _fill(ters, len(got), rnd).values() for x in g]   # equal terciles
        take += got
        rep[name] = (len(bins[name]), len(got))
    return take, rep


def sample_cover(rows) -> dict:
    """The fit sample per outdoor bin (STRAT_BINS): rows, distinct hours and distinct days (per unit): 1-minute rows
    within an hour are strongly correlated, so the hours and days are the effective sample size."""
    out = {}
    for lo, hi, name in STRAT_BINS:
        rr = [r for r in rows if lo <= r['out'] < hi]
        unit = lambda r: round((r['ts'] % 1) * 1000)          # rows_for: ts + unit index × 1e-3
        out[name] = {'rows': len(rr), 'hours': len({(unit(r), int(r['ts'] // 3600)) for r in rr}),
                     'days': len({(unit(r), int(r['ts'] // 86400)) for r in rr})}
    return out


def units_report_md(name: str, report: dict, strata: dict) -> str:
    """The units report of one run (markdown): per unit the registry's status and reason, the window, the rows
    before and after cleaning and per temperature bin, the exclusions found in the run, and what is to be revisited."""
    bins = [b[2] for b in STRAT_BINS]
    out = [f'## Units of {name}', '',
           '| Unit | Label | Status | Window | Steady rows | In window | Fit | Test | Coverage | Fit rows ' + ' / '.join(bins)
           + ' °C | Reason |', '|---:|---|---|---|---:|---:|---:|---:|---:|---|---|']
    for sid, r in report.items():
        w = r.get('window') or {}
        win = ' '.join(x for x in (f"from {w['from']}" if w.get('from') else '', f"before {w['until']}" if w.get('until') else '',
                                   f"(data from {w['data_from']})" if w.get('data_from') else '') if x)
        st = r['status'] + (', held out' if r.get('held_out') and r['status'] != 'holdout' else '')
        cov = f"{100 * r['coverage']:.0f} %" if r.get('coverage') is not None else ''
        fb = ' / '.join(str((r.get('fit_rows_by_bin') or {}).get(b, 0)) for b in bins)
        out.append(f"| {sid} | {r.get('label', '')} | {st} | {win} | {r.get('rows_steady', '')} | {r.get('rows_window', '')} | "
                   f"{r.get('rows_fit', '')} | {r.get('rows_test', '')} | {cov} | {fb} | {r.get('reason', '').replace('|', '/')} |")
    exc = [(sid, e) for sid, r in report.items() for e in (r.get('cleaning') or {}).get('exclusions', [])]
    out += ['', '### Exclusions found in this run', '']
    out += [f"- {sid}: {e['reason']}" + ''.join(f", {k} {e[k]}" for k in ('events', 'samples') if k in e) for sid, e in exc] or ['- none']
    if strata:
        out += ['', '### Stratified fit rows per Series (available → taken)', '']
        out += [f'- {g}: ' + ', '.join(f'{b} {n0}→{n1}' for b, (n0, n1) in rep.items()) for g, rep in strata.items()]
    rv = [(sid, r['revisit']) for sid, r in report.items() if r.get('revisit')]
    try:
        rv += [(int(u['id']), u['revisit']) for u in REG.revisits() if int(u['id']) not in report]
    except Exception:                                          # the report never fails the run
        pass
    if rv:
        out += ['', '### To revisit (unit registry)', ''] + [f'- {sid}: {t}' for sid, t in rv]
    return '\n'.join(out) + '\n'


def rows_for(RF, HY, p, raw, n, seed=3, unit=None, idx=0):
    """Fit rows with the frequency inferred under p; a stratified sample of n (by outdoor temperature)."""
    out = []
    for r, hz in zip(raw, _par_hz(RF, HY, p, 0, [raw], list(range(len(raw))))):
        if hz is None:
            continue
        ts = r['ts'] + idx * 1e-3                       # unique across units (same clock times)
        if unit is not None:
            UNIT_OF[ts] = unit
        out.append({'ts': ts, 'f': hz, 'pel': r['pel'], 'q': r['q'], 'flow': r['flowT'], 'inlet': r['retT'],
                    'out': r['out'], 'rh': r['rh'], 'lpm': r['lpm'], 'run': r['run'], 'dfr_since': r.get('dfr_since'),
                    'qs_t': 0.05, 'qs_f': 0.01 * r['lpm'], 'hw': r.get('hw')})   # class-2 meter: matched pair, ultrasonic flow
    return out


def _tilt(e):
    """Least squares of the heat error (%) on the inferred Hz and the return temperature: (% per Hz, % per K)."""
    if len(e) < 30:
        return None, None
    X = [(1.0, h, t) for _, h, t in e]; y = [x[0] for x in e]
    A = [[sum(a[i] * a[j] for a in X) for j in range(3)] for i in range(3)]; b = [sum(a[i] * v for a, v in zip(X, y)) for i in range(3)]
    M = [A[i] + [b[i]] for i in range(3)]
    for i in range(3):
        pv = max(range(i, 3), key=lambda k: abs(M[k][i])); M[i], M[pv] = M[pv], M[i]
        if abs(M[i][i]) < 1e-12:
            return None, None
        for k in range(3):
            if k != i:
                fc = M[k][i] / M[i][i]; M[k] = [u - fc * v for u, v in zip(M[k], M[i])]
    c = [M[i][3] / M[i][i] for i in range(3)]
    return round(c[1], 3), round(c[2], 3)


# ---- in-job parallelism (--par N): rows split over N forked workers; the result is identical (same order) ----
_PAR = {'n': 1, 'pool': None, 'rows': None, 'chunks': None}
_W: dict = {}


def _w_init(chunks, raws):
    _W['chunks'], _W['raws'] = chunks, raws


def _w_resid(args):
    import math as _m
    p, ci, n = args
    RF, FIT, o = _W['RF'], _W['FIT'], _W['opts']
    out = []
    for row in _W['chunks'][ci]:
        w = _m.sqrt(row.get("_w", 1.0) / n)
        out += [v * w for v in RF.residuals(p, row, FIT.pump_kw(row["lpm"]), o.factor(p, row), o.q_sigma_meas, o.cool_sensors)]
    return out


def _w_hz(args):
    p, ri, a, b = args
    RF, HY = _W['RF'], _W['HY']
    hz, hint = [], None
    for r in _W['raws'][ri][a:b]:
        x = oem.infer_hz(RF, HY, p, r, hint=hint)
        hint = x if x is not None else hint
        hz.append(x)
    return hz


def _par_hz(RF, HY, p, ri, raw_list, idx):
    """Inferred Hz for raw_list[ri][i] for i in idx (list of indices, increasing); in parallel when --par > 1."""
    n = _PAR['n']
    if n <= 1 or len(idx) < 200:
        out, hint = [], None
        for i in idx:
            x = oem.infer_hz(RF, HY, p, raw_list[ri][i], hint=hint)
            hint = x if x is not None else hint
            out.append(x)
        return out
    import multiprocessing as mp
    sub = [[raw_list[ri][i] for i in idx]]
    step = -(-len(idx) // n)
    try:
        with mp.get_context('fork').Pool(n, initializer=_par_init_hz, initargs=(sub,)) as pool:
            parts = pool.map(_w_hz, [(p, 0, a, min(len(idx), a + step)) for a in range(0, len(idx), step)])
    except (PermissionError, OSError) as e:              # no semaphores (e.g. a container): serial from now on
        print('in-job parallelism not available:', e, flush=True); _PAR['n'] = 1
        return _par_hz(RF, HY, p, ri, raw_list, idx)
    return [x for part in parts for x in part]


def _par_init_hz(raws):
    _W['raws'] = raws
    _W['RF'], _W['FIT'], _W['HY'], _ = _MODS


def _par_init_rows(chunks):
    _W['chunks'] = chunks
    _W['RF'], _W['FIT'], _W['HY'], _ = _MODS


_MODS: tuple = ()


def _start_pool(rows, opts):
    """The worker pool for this round's rows (forked: the workers inherit the modules and opts); None when not available."""
    import multiprocessing as mp
    n = _PAR['n']
    if _PAR['pool'] is not None:
        _PAR['pool'].terminate(); _PAR['pool'] = None
    step = -(-len(rows) // n)
    chunks = [rows[a:a + step] for a in range(0, len(rows), step)]
    _W['chunks_parent'], _W['opts'] = chunks, opts
    try:
        _PAR['pool'] = mp.get_context('fork').Pool(len(chunks), initializer=_par_init_rows, initargs=(chunks,))
    except (PermissionError, OSError) as e:
        print('in-job parallelism not available:', e, flush=True); _PAR['n'] = 1; _PAR['pool'] = None
        return
    _PAR['rows'] = rows


def _pool_rows(p, rows, opts):
    """FitOptions.row_residuals with the worker pool: the default per-row residuals, computed in parallel."""
    if _PAR['pool'] is None or rows is not _PAR['rows']:
        return _MODS[1].row_residuals(p, rows, opts)
    parts = _PAR['pool'].map(_w_resid, [(p, ci, max(1, len(rows))) for ci in range(len(_W['chunks_parent']))])
    return [v for part in parts for v in part]


DPD = 'discharge_pressure_drop_coefficient'
LOG_PRIORS: dict = {}   # --dpd-per-series: name → (ref, scale, sd) (cycle_fit.FitOptions.log_priors)


def dpd_scale(RF, base_hw: str, hw: str) -> float:
    """The discharge drop's hardware scaling from the base Series to another: k ∝ 1/A² of the discharge line, its
    cross-section sized with the capacity, i.e. the compressor displacement: k_hw = k_base · (V_base / V_hw)²."""
    vb = RF.for_hw({}, base_hw).get('compressor_displacement_m3')
    vh = RF.for_hw({}, hw).get('compressor_displacement_m3')
    return (vb / vh) ** 2 if vb and vh else 1.0


def _resid_row(RF, p, col, r, hz, pt, uf, sid, e_q):
    """--resid: one held-out row into the collector: its features and the electricity residual at the measured heat
    (first order: the model's dP/dHz and dQ/dHz at the row)."""
    e_p = None
    try:
        pt1 = RF.heating(RF.for_hw(p, r.get('hw')), hz + 1.0, r['retT'], r['lpm'], r['out'], r['rh'], None)
        sq, sp = pt1.heat_kw - pt.heat_kw, pt1.power_kw - pt.power_kw
        if sq > 1e-4:
            q_true = (r['q'] - p.get('delta_t_sensor_offset_k', 0.0) * r['lpm'] * RF.CW + startup_kw(RF.for_hw(p, r.get('hw')), r, pt.heat_kw * uf)) / uf
            e_p = -100.0 * (q_true - pt.heat_kw) / sq * sp / r['pel']
    except (ValueError, OverflowError, ZeroDivisionError):
        pass
    label = (REPORT.get(sid) or {}).get('label') or str(r.get('hw'))
    col.add(str(sid), label, RESIDM.features(r, hz, pt, RESID['t0'], oem.SIZE_KW.get(sid)), e_q, e_p, r['ts'])


def fit_set(args):
    """One fit (pooled or one unit): outer iterations of infer-Hz → fit."""
    name, raws, start, n_rows, outer, iters, unit_gain, unit_ids, extra, seed, val_raws = args
    val_raws = val_raws or raws
    RF, FIT, HY, TAB = core.load()
    free = {**FREE, **HW_FREE, **extra}
    global _MODS
    _MODS = (RF, FIT, HY, TAB)
    p = dict(start)
    if OPTS['newton']:                                       # converged cycle (the default: 10 relaxation steps); travels with p
        p['_newton'] = True
    o = dict(q_sigma_meas=True, unpin={**{k: (p.get(k, v[0]), p.get(k, v[0])) for k, v in RF.PARAMS.items() if k not in free}, **free})
    if unit_gain:                                            # one Unit heat factor per unit (meter / installation), no prior
        o['group'] = lambda row: UNIT_OF.get(row.get('ts'), 'u?')   # each; their mean ln held at 0 (cycle_fit.ANCHOR_SD)
    if OPTS['direct']:
        o['row_residuals'] = _direct_rows
    elif _PAR['n'] > 1:
        o['row_residuals'] = _pool_rows
    if LOG_PRIORS:
        o['log_priors'] = dict(LOG_PRIORS)
    if TABLE_FIT.get('panasonic'):                           # --tables: the manufacturer points as extra residuals
        o['table'] = (TABLE_FIT['panasonic'], TABLE_FIT['weight'], None)
    if TABLE_FIT.get('keymark'):
        o['cold_table'] = (TABLE_FIT['keymark'], TABLE_FIT['weight'], None)
    opts = FIT.FitOptions(**o)
    per = max(50, n_rows // max(1, len(raws)))
    cost = None
    rows = []                                                # --eval (outer 0): no fit rows
    FLOOR['rows'] = {}
    if FLOOR['sigma'] > 0:
        for i, raw in enumerate(raws):
            fr = floor_rows(raw, FLOOR['air'])
            key = f'{FIT.FACTOR_KEY}u{unit_ids[i]}' if unit_gain else 'none'
            if fr:
                FLOOR['rows'][key] = fr
            print(f'  hz floor {key}: {len(fr)} rows (air >= {FLOOR["air"]} C), heat {S.median(r["q"] for r in fr) if fr else 0:.2f} kW, '
                  f'ln(heat / model at {HZ_FLOOR} Hz) at start {floor_ratio(RF, p, fr, key):+.3f}', flush=True)
    for o in range(outer):
        t_o = time.time()
        rows = []
        for i, raw in enumerate(raws):
            if OPTS.get('no_oem'):                               # --no-oem: the tables only
                break
            if OPTS.get('stratified'):                       # --stratify: the rows are already the sample
                rows += rows_for(RF, HY, p, raw, len(raw), unit=f'u{unit_ids[i]}' if unit_gain else None, idx=i)
                continue
            stride = max(1, len(raw) // (3 * per))
            pool = raw[(seed * 7919) % stride::stride]
            extra = []
            if EDGE['share'] > 0:                            # add edge candidates: cold air, or high power (a high-Hz proxy)
                extra = _edge_candidates(raw, set(id(r) for r in pool), 2 * per, seed + o)
            rr = rows_for(RF, HY, p, pool + extra, per, unit=f'u{unit_ids[i]}' if unit_gain else None, idx=i)
            if EDGE['share'] > 0 and len(rr) > per:
                ex = frozenset(r['ts'] + i * 1e-3 for r in extra)
                rows += (sr := _edge_sample(FIT, rr, per, seed + o, ex))
                if o == 0:
                    print(f'  edge u{unit_ids[i]}: {sum(map(_is_edge, sr))} of {len(sr)} sampled rows at an edge '
                          f'({sum(map(_is_edge, rr))} edge rows found)', flush=True)
            else:
                rows += FIT.sample_rows(rr, per, seed=3 + seed) if len(rr) > per else rr
        t_inf = time.time() - t_o
        if not rows and not OPTS.get('no_oem'):              # no row with a solvable frequency: report, don't crash
            print(f'  outer {o + 1}: no usable fit rows (the frequency could not be inferred for any row)', flush=True)
            break
        if OPTS['direct']:
            _add_slopes(RF, FIT, p, rows)
        if _PAR['n'] > 1 and rows:
            _start_pool(rows, opts)
        p, cost = FIT.fit(rows, {k: v for k, v in p.items() if not k.startswith(FIT.FACTOR_KEY)} | ({k: v for k, v in p.items() if k.startswith(FIT.FACTOR_KEY)} if unit_gain else {}), iters=iters, opts=opts)
        print(f'  outer {o + 1}: infer {t_inf:.1f} s, fit {time.time() - t_o - t_inf:.1f} s on {len(rows)} rows', flush=True)
    if _PAR['pool'] is not None:
        _PAR['pool'].terminate(); _PAR['pool'] = None
    for key, fr in FLOOR['rows'].items():
        print(f'  hz floor {key}: ln(heat / model at {HZ_FLOOR} Hz) after the fit {floor_ratio(RF, p, fr, key):+.3f}', flush=True)
    train_bias = {}                                          # in-sample: the last round's fit rows, heat at their Hz × factor
    for r in rows:
        try:
            qm = RF.heating(RF.for_hw(p, r.get('hw')), r['f'], r['inlet'], r['lpm'], r['out'], r.get('rh'), None).heat_kw
        except (ValueError, OverflowError, ZeroDivisionError):
            continue
        if r['q'] > 0.3 and qm > 0:
            g = UNIT_OF.get(r['ts'], 'u?')
            train_bias.setdefault(g, []).append(100 * (r['q'] - qm * opts.factor(p, r)) / r['q'])
    t_v = time.time()
    # validation on all rows (inferred Hz under the final p): heat error by inferred Hz and return temperature
    stats = {'_sample': sample_cover(rows)}                    # the last fit sample per outdoor bin (taken out in main)
    col = RESIDM.Collector() if RESID['on'] else None
    for i, raw in enumerate(val_raws):
        uf = p.get(f'{FIT.FACTOR_KEY}u{unit_ids[i]}', 1.0) if unit_gain else 1.0   # the unit's Unit heat factor
        e, inv, pbin, grid, months, dhw_e, obins = [], [], {}, {}, {}, {}, {}
        vr = raw[::max(1, len(raw) // VAL_ROWS)]
        for r, hz in zip(vr, _par_hz(RF, HY, p, 0, [vr], list(range(len(vr))))):
            if hz is None:
                continue
            if r.get('dhw'):                                 # hot-water rows: scored apart (the heating score stays comparable)
                qd = RF.heating(RF.for_hw(p, r.get('hw')), hz, r['retT'], r['lpm'], r['out'], r['rh'], None).heat_kw * uf
                ed = 100 * (r['q'] - qd) / r['q']
                fb = '<45' if r['flowT'] < 45 else '45-50' if r['flowT'] < 50 else '50-55' if r['flowT'] < 55 else '55+'
                dhw_e.setdefault('all', []).append(ed); dhw_e.setdefault(fb, []).append(ed)
                dhw_e.setdefault('m:' + time.strftime('%Y-%m', time.gmtime(r['ts'])), []).append(ed)
                continue
            pt_ = RF.heating(RF.for_hw(p, r.get('hw')), hz, r['retT'], r['lpm'], r['out'], r['rh'], None)
            q = pt_.heat_kw * uf                             # measured = model × factor
            q += p.get('delta_t_sensor_offset_k', 0.0) * r['lpm'] * RF.CW
            q -= startup_kw(RF.for_hw(p, r.get('hw')), r, pt_.heat_kw * uf)
            e.append((100 * (r['q'] - q) / r['q'], hz, r['retT']))
            if col is not None:
                _resid_row(RF, p, col, r, hz, pt_, uf, unit_ids[i], e[-1][0])
            inv.append((100 * (r['q'] - q) / r['q'], hz, 1.0 / max(0.5, r['flowT'] - r['retT'])))
            dT = r['flowT'] - r['retT']
            for gname, bx in (('hz_x_dT', ('<3' if dT < 3 else '3-4' if dT < 4 else '4-5' if dT < 5 else '5-7' if dT < 7 else '7+')),
                              ('hz_x_out', ('<-7' if r['out'] < -7 else '<-2' if r['out'] < -2 else '-2..3' if r['out'] < 3 else '3..8' if r['out'] < 8 else '8+')),
                              ('hz_x_ret', ('<28' if r['retT'] < 28 else '28-32' if r['retT'] < 32 else '32-36' if r['retT'] < 36 else '36+')),
                              ('hz_x_lpm', ('<12' if r['lpm'] < 12 else '12-16' if r['lpm'] < 16 else '16-20' if r['lpm'] < 20 else '20+'))):
                hb = '<25' if hz < 25 else '25-35' if hz < 35 else '35-45' if hz < 45 else '45+'
                grid.setdefault(gname, {}).setdefault(hb + '|' + bx, []).append(e[-1][0])
            pbin.setdefault('<0.6kW' if r['pel'] < 0.6 else '0.6-1.2kW' if r['pel'] < 1.2 else '>1.2kW', []).append(e[-1][0])
            months.setdefault(time.strftime('%Y-%m', time.gmtime(r['ts'])), []).append(e[-1][0])
            t_o = r['out']
            obins.setdefault('<-7' if t_o < -7 else '-7..-2' if t_o < -2 else '-2..2' if t_o < 2 else '2..7' if t_o <= 7 else '>7', []).append(e[-1][0])
        if col is not None and i < len(raws) and raws[i]:   # in-sample (fit period): the unit's bias per heating season
            tr = raws[i][::max(1, len(raws[i]) // RESID['train_rows'])]
            for r, hz in zip(tr, _par_hz(RF, HY, p, 0, [tr], list(range(len(tr))))):
                if hz is None or r.get('dhw'):
                    continue
                try:
                    qt = RF.heating(RF.for_hw(p, r.get('hw')), hz, r['retT'], r['lpm'], r['out'], r['rh'], None).heat_kw * uf
                except (ValueError, OverflowError, ZeroDivisionError):
                    continue
                qt += p.get('delta_t_sensor_offset_k', 0.0) * r['lpm'] * RF.CW - startup_kw(RF.for_hw(p, r.get('hw')), r, qt)
                col.add_train(str(unit_ids[i]), r['ts'], 100 * (r['q'] - qt) / r['q'])
        tilt = _tilt(e)
        tdt = _tilt(inv)                                     # the same on (Hz, 1/ΔT): measurement offset vs physics
        print(f'  validation {time.time() - t_v:.1f} s', flush=True)
        tb = train_bias.get(f'u{unit_ids[i]}', [])
        stats[str(unit_ids[i])] = {'unit_heat_factor': round(uf, 4),
                                   'unit_heat_factors': {k[len(FIT.FACTOR_KEY):]: round(v, 4) for k, v in p.items() if k.startswith(FIT.FACTOR_KEY)},
                                   'train_bias_pct': round(S.median(tb), 2) if tb else None, 'train_n': len(tb), 'n': len(e), 'pct_per_Hz': tilt[0], 'pct_per_K_return': tilt[1], 'joint_pct_per_Hz': tdt[0], 'pct_per_invdT': tdt[1],
                                   'by_power': {k: round(S.median(v), 2) for k, v in sorted(pbin.items())},
                                   'by_month': {k: [round(S.median(v), 2), round(S.median(abs(x) for x in v), 2), len(v)] for k, v in sorted(months.items())},   # [bias %, abs %, n]
                                   'by_out_mean': {k: [round(S.fmean(v), 2), round(S.fmean(abs(x) for x in v), 2), len(v)] for k, v in obins.items()},   # outdoor °C bins: [mean bias %, MAPE %, n]
                                   'by_month_mean': {k: [round(S.fmean(v), 2), round(S.fmean(abs(x) for x in v), 2), len(v)] for k, v in sorted(months.items())},
                                   'mape_pct': round(S.fmean(abs(x[0]) for x in e), 2) if e else None,
                                   'dhw': {k: [round(S.median(v), 2), round(S.median(abs(x) for x in v), 2), len(v)] for k, v in sorted(dhw_e.items())},   # hot-water rows: [bias %, abs %, n] all / by flow °C / by month
                                   'grids': {g: {k: [round(S.median(v), 1), len(v)] for k, v in sorted(d.items()) if len(v) >= 20}
                                             for g, d in grid.items()}, 'bias_pct': round(S.median(x[0] for x in e), 2) if e else None, 'mean_pct': round(S.fmean(x[0] for x in e), 2) if e else None,
                             'abs_pct': round(S.median(abs(x[0]) for x in e), 2) if e else None,
                             'lt25Hz_pct': round(S.median([x[0] for x in e if x[1] < 25] or [math.nan]), 2),
                             'ge35Hz_pct': round(S.median([x[0] for x in e if x[1] >= 35] or [math.nan]), 2)}
    stats['_se'] = {k: v for k, v in FIT.LAST.items() if not k.startswith(FIT.FACTOR_KEY)}   # Gauss–Newton standard errors
    if col is not None:
        stats['_resid'] = col.summary()
    return name, {k: (round(v, 6) if isinstance(v, float) else v) for k, v in p.items() if not k.startswith(FIT.FACTOR_KEY)}, cost, stats


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(__file__), 'cache'))
    ap.add_argument('--per-unit', action='store_true')
    ap.add_argument('--rows', type=int, default=600)
    ap.add_argument('--outer', type=int, default=3)
    ap.add_argument('--iters', type=int, default=12)
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 2)
    ap.add_argument('--idle-heat', action='store_true', help='drop rows within 3 h of heat metered while the heat pump is idle')
    ap.add_argument('--uaw-area', default='', help='"spec" (the hardware files) or label:m2,... — the plate exchanger from its spec: uaw@hw = kplate × the '
                    'heat-transfer area of that type ((plates − 2) × plate width × length, service manuals), with ONE shared '
                    'coefficient kplate (kW/K per m², fitted or pinned with --extra kplate=lo:hi); uaw is then no free size')
    ap.add_argument('--hw-base', default='', help='label:series[:own+own] — a Model inherits its Series\' fitted sizes (the '
                    'link comes from the hardware files); this only limits the Model\'s own sizes (e.g. L9:L:uaw)')
    ap.add_argument('--units', default='')
    ap.add_argument('--interval', type=int, default=300, help='data resolution in seconds (300 or 60)')
    ap.add_argument('--offline', action='store_true', help='use only cached data (no downloads)')
    ap.add_argument('--unit-gain', action='store_true', help='pooled fit with one Unit heat factor per unit (no prior; their mean ln held at 0)')
    ap.add_argument('--extra', default='', help='extra free parameters: k=lo:hi,... (e.g. kinv2=0:0.15,dps=0:10)')
    ap.add_argument('--seed', type=int, default=0, help='row-sampling seed (and, with --days, the window)')
    ap.add_argument('--days', type=float, default=0, help='fit on this many consecutive heating days per unit '
                    '(placed by --seed); validation stays on all data: how much data a unit needs')
    ap.add_argument('--no-flowcal', action='store_true', help='no effect (kept for old fit rounds): the flow calibration factor was removed')
    ap.add_argument('--direct', action='store_true', help='fit the heat at the measured electricity (frequency eliminated per row)')
    ap.add_argument('--huber', type=float, default=0.0, help='--direct: robust loss, linear beyond k sigma (e.g. 2)')
    ap.add_argument('--newton', action='store_true', help='solve the cycle to convergence (Newton) instead of 10 relaxation steps')
    ap.add_argument('--start', default='stage1',
                    help="start from stage 1, or from the integration's own defaults (the live model; with --outer 0: no fit)")
    ap.add_argument('--air', default='sensor', choices=('sensor', 'weather'), help="the air temperature: the unit's sensor or the weather archive")
    ap.add_argument('--score-interval', type=int, default=0, help='s: take the held-out test rows (--test-from) from the '
                    'steady rows at this interval instead of the fit interval (one common test set across resolutions; 0: off)')
    ap.add_argument('--test-from', default='', help='YYYY-MM-DD: fit on the rows before, validate on the rows from it')
    ap.add_argument('--par', type=int, default=1, help='split rows over N forked workers inside one fit (same result)')
    ap.add_argument('--profile', action='store_true', help='cProfile the fit; prints the top functions')
    ap.add_argument('--no-backup-heater', action='store_true', help='drop rows around backup-heater and other-load steps (heaters.py, any interval)')
    ap.add_argument('--no-heater', action='store_true', help='drop rows with the backup heater on (1-minute data only)')
    ap.add_argument('--stable', type=float, default=None, help='K: steady rows only where the flow temperature moved ≤ this '
                    'over 5 min and the heat ≤ 1.3 × the rated size (drops defrost / hot-water recovery transients)')
    ap.add_argument('--plan-units', default='', help='after the fit: score the plan way round (power from heat, flow '
                    'temperature, flow, weather) on these units from --plan-from (physplan.py)')
    ap.add_argument('--plan-from', default='2026-11-01')
    ap.add_argument('--plan-days', type=int, default=30, help='the plan-mode test window from --plan-from (days)')
    ap.add_argument('--hz-floor', type=float, default=0.0, help='sigma (ln heat) of a soft constraint per unit: its lowest '
                    'steady heat in mild weather = the model heat at 19-20 Hz (the J minimum); 0 = off')
    ap.add_argument('--hz-floor-air', type=float, default=7.0, help='°C: mild weather for --hz-floor')
    ap.add_argument('--name', default='', help='output models/<name>.json (default <series>_stage2)')
    ap.add_argument('--multi', default='', help='one generalized model: also the units of these series (e.g. TC,L), each '
                    'with its hardware constants (hardware files) and its own --hw-free sizes ("name@hardware")')
    ap.add_argument('--data-from', default='', help='YYYY-MM: fit and score only on cached months from this one')
    ap.add_argument('--edge-weight', type=float, default=0.0, help='share (0-1) of each unit\'s fit sample taken from edge '
                    'rows (inferred Hz >= --edge-hz or outdoor < --edge-air), when available')
    ap.add_argument('--edge-hz', type=float, default=45.0)
    ap.add_argument('--edge-air', type=float, default=0.0)
    ap.add_argument('--weather', default='hist-forecast', choices=('hist-forecast', 'era5'),
                    help="the weather source of the rows' wx_* (and --air weather): Open-Meteo's forecast models "
                         "(Historical Forecast API, as the integration's forecast) or the ERA5 reanalysis (fits before 9 Dec 2026)")
    ap.add_argument('--include-dhw', action='store_true', help='also fit on steady rows within hot-water runs (units whose meter sees '
                    'hot-water heat; 10 min after each valve switch skipped); the test is scored on heating rows (validation_pooled) and on '
                    'hot-water rows (per unit "dhw") separately')
    ap.add_argument('--holdout', default='', help='units scored but not fitted (no rows, no level: 1); a hardware type with all '
                    'its units held out keeps its prior sizes (only its manual constants): leave one type out')
    ap.add_argument('--hw-free', default='uac,uaw,eta', help='with --multi: parameters fitted per hardware type')
    ap.add_argument('--dpd-per-series', type=float, default=0.0, help='with --multi: each Series its own discharge drop k '
                    '(Δp = k·ṁ²/ρ), soft prior (this sd of ln k) around the base Series\' k × (V_base/V_hw)²; the base k '
                    'free with --extra dpd=lo:hi')
    ap.add_argument('--set', default='', help='name=value,...: fixed parameter values (not fitted), e.g. '
                    'pin_volumetric_to_rated=1 (the leak from the datasheet\'s volumetric efficiency, ADR-0002)')
    ap.add_argument('--stratify', default='', help='"temp", "temp,hz", "temp:soft[,hz]": stratified fit rows per Series (see '
                    'stratified_rows): outdoor bins <-7, -7..-2, -2..2, 2..7, 7..12, >12 C on the fit\'s air '
                    'temperature, each with an equal share of the Series\' row budget, a sparse bin keeps all its rows '
                    'and passes the rest on (water filling); "soft": shares ∝ the square root of the bin\'s rows; "hz": inside a bin the same again over the terciles of the '
                    'electrical power (the frequency proxy: the frequency is inferred later)')
    ap.add_argument('--max-unit-rows', type=int, default=0, help='keep at most this many steady rows per unit (every k-th, '
                    'in time order) right after loading: the runner\'s memory with many long-history units (0: all)')
    ap.add_argument('--unit-until', default='', help='sid:YYYY-MM-DD,...: only rows before this date for that unit '
                    '(fit and test); overrides the registry\'s window (config/units.yaml: from / until)')
    ap.add_argument('--include-out', default='', help='sid,...: use these units although the registry has them out '
                    '(a round\'s override; the report says so)')
    ap.add_argument('--hw-set', default='', help='hw:name=value+name=value,...: override hardware constants of a Series or '
                    'Model for this fit (e.g. M:scroll_compressor=0+injection_present=0: the M as a rotary, a baseline)')
    ap.add_argument('--tables', default='', help='panasonic, keymark or panasonic,keymark: manufacturer tables as fit '
                    'points (tables.py) for the Models of the fitted Series; each source weighs --table-weight against '
                    'the OEM rows (whose residuals sum to about 1)')
    ap.add_argument('--table-weight', type=float, default=1.0, help='weight of each table source (default 1: as the OEM rows)')
    ap.add_argument('--no-oem', action='store_true', help='fit on the tables only (no OEM rows; still scored on the OEM test set)')
    ap.add_argument('--hw-group', default='', help='name:series+series:param+param — with --multi: these parameters are '
                    'shared by a group of Series (e.g. one compressor family, JD:TC+L:compressor_efficiency+...) as '
                    '"param@name", fitted on the group\'s rows; the other Series keep the shared value')
    ap.add_argument('--resid', action='store_true', help='residual analysis of the held-out rows (resid.py): per unit and '
                    'Series, binned and sloped against the drivers; and the table points on the outdoor x water grid')
    ap.add_argument('--table-holdout', type=int, default=0, help='with --tables: every k-th point per Model and source is not '
                    'fitted and is scored apart (table_scores_held)')
    ap.add_argument('--eval', default='', help='no fit: score this result file\'s parameters (and Unit heat factors) with '
                    'the round\'s setup (same flags as the fit it came from)')
    ap.add_argument('--table-defrost', default='', help='lo:hi — the table points\' integrated defrost loss: their '
                    'electricity = steady model × (1 + d·w(T)), w peaking at +1 °C (tables.defrost_factor), d fitted')
    ap.add_argument('--startup-rel', action='store_true', help='the start-up deficit as a share of the model heat '
                    '(startup_heat_deficit_kw read as a share) instead of kW')
    ap.add_argument('--startup-clock', default='run', choices=('run', 'defrost'), help='the start-up heat deficit '
                    '(startup_heat_deficit_kw, startup_time_constant_min; free with --extra) counts from the start, or '
                    'from the start or the last defrost')
    a = ap.parse_args(argv)
    RESID['on'] = a.resid
    SU['clock'] = a.startup_clock
    SU['rel'] = a.startup_rel
    oem.STABLE_K = a.stable
    oem.NO_HEATER = a.no_heater
    oem.IDLE_HEAT = a.idle_heat
    oem.INCLUDE_DHW = a.include_dhw
    oem.WEATHER = a.weather
    oem.DATA_FROM = a.data_from or ''                       # also the heater detection and the plan scoring
    print(f'weather: {a.weather}', flush=True)
    oem.BACKUP_HEATER = a.no_backup_heater
    RF, FIT, HY, TAB = core.load()
    if a.table_defrost:                                      # the table points' integrated defrost loss (tables.defrost_factor)
        lo, hi = (float(x) for x in a.table_defrost.split(':'))
        RF.PARAMS[TB_DEFROST] = (0.5 * (lo + hi), lo, hi, 0.02)
        FREE[TB_DEFROST] = (lo, hi)
        print(f'tables: defrost loss share free in [{lo}, {hi}]', flush=True)
    for spec in (x for x in a.hw_set.split(',') if x):         # --hw-set: hardware constants overridden for this fit
        hwn, kvs = spec.split(':')
        hwn = LABEL_HW.get(hwn, hwn)
        RF.register_hardware(hwn, {**RF.HARDWARE.get(hwn, {}), **{RF.legacy_name(k): float(v) for k, v in
                                                                    (kv.split('=') for kv in kvs.split('+'))}}, RF.SERIES_OF.get(hwn))
        print(f'hardware {hwn}: constants set {kvs}', flush=True)
    ser = SERIES[a.series]
    st1 = core.load_model(f'{a.series}_stage1')
    if a.start == 'stage1':
        start = {**RF.defaults(), **RF.from_legacy(st1['params'])}
    elif a.start == 'defaults':
        start = RF.defaults()
    else:                                                    # a parameter file (e.g. the live model's parameters)
        with open(a.start) as f:                             # older files: the short parameter names (from_legacy)
            start = {**RF.defaults(), **RF.from_legacy(json.load(f)['params'])}
    series_list = [a.series] + [x for x in a.multi.split(',') if x]
    for kv in (x for x in a.set.split(',') if x):              # --set: fixed values (not in FREE: pinned at these)
        k, v = kv.split('=')
        start[RF.legacy_name(k)] = float(v)
        print(f'fixed: {RF.legacy_name(k)} = {float(v)}', flush=True)
    member = {u: sk for sk in reversed(series_list) for u in SERIES[sk]['oem']}
    units = [int(u) for u in a.units.split(',')] if a.units else sorted(member)
    REGU = REG.by_id()
    forced = {int(x) for x in a.include_out.split(',') if x}
    for u in units:                                           # the registry decides; a round may override (--include-out)
        st = (REGU.get(u) or {}).get('status')
        if u not in member and u not in forced:
            raise SystemExit(f'unit {u}: ' + (f'out in the unit registry ({REGU[u]["reason"]}); --include-out {u} to use it anyway'
                                              if st == 'out' else 'not in the unit registry (tools/modelbuild/config/units.yaml)'))
    for u in forced & set(units) - set(member):               # an out unit: its Series' label (the L 09 Model: L9)
        r = REGU.get(u) or {}
        member[u] = 'L9' if r.get('model') == 'WDG09LE5' else r.get('series', a.series)
    hw_of = {u: member.get(u, a.series) for u in units}
    if a.uaw_area == 'spec':                                 # the areas from the hardware files (plates × plate size)
        area = {sk: RF.for_hw({}, LABEL_HW.get(sk, sk))['plate_hex_area_m2'] for sk in series_list}
    else:
        area = {k: float(v) for k, v in (x.split(':') for x in a.uaw_area.split(',') if x)} if a.uaw_area else {}
    hw_free = [RF.legacy_name(x) for x in a.hw_free.split(',') if x]
    EXB = {RF.legacy_name(kv.split('=')[0]): tuple(float(x) for x in kv.split('=')[1].split(':')) for kv in a.extra.split(',') if kv}
    for sk in series_list:
        hwn = LABEL_HW.get(sk, sk)                           # the cycle model's hardware name (L9 → the WDG09LE5 Model)
        own = None                                           # --hw-base: a Model's own sizes; the rest from its Series
        for spec in (x for x in a.hw_base.split(',') if x.count(':') >= 1):
            v_, b_, *o_ = spec.split(':')
            if v_ == sk and b_ in series_list and sk != a.series:
                if RF.SERIES_OF.get(hwn) != LABEL_HW.get(b_, b_):
                    raise SystemExit(f'--hw-base {spec}: {hwn} is not a Model of the {b_} Series (hardware files)')
                own = {RF.legacy_name(x) for x in o_[0].split('+')} if o_ and o_[0] else set()
        if sk in area:                                       # the plate exchanger's heat-transfer area (m²), given here
            RF.register_hardware(hwn, {**RF.HARDWARE.get(hwn, {}), 'plate_hex_area_m2': area[sk]}, RF.SERIES_OF.get(hwn))
        if sk == a.series:
            continue
        prior = os.path.join(os.path.dirname(__file__), f'{sk}_prior.json')
        pr = RF.from_legacy(json.load(open(prior))['params']) if os.path.exists(prior) else {}
        for k in (x for x in hw_free if own is None or x in own):
            start[k + '@' + hwn] = pr.get(k, start.get(k, RF.PARAMS[k][0]))
            RF.PARAMS[k + '@' + hwn] = RF.PARAMS[k]
            HW_FREE[k + '@' + hwn] = FREE[k] if k in FREE else EXB.get(k, (RF.PARAMS[k][1], RF.PARAMS[k][2]))   # else --extra's bounds
        if a.dpd_per_series > 0 and (own is None or DPD in own):
            sc = dpd_scale(RF, LABEL_HW.get(a.series, a.series), hwn)
            k0 = start.get(DPD, RF.PARAMS[DPD][0]) * sc
            start[DPD + '@' + hwn] = k0
            RF.PARAMS[DPD + '@' + hwn] = RF.PARAMS[DPD]
            HW_FREE[DPD + '@' + hwn] = (k0 / 30.0, k0 * 30.0)
            LOG_PRIORS[DPD + '@' + hwn] = (DPD, sc, a.dpd_per_series)
            print(f'discharge drop {hwn}: own k, prior {sc:.3f} x the {a.series} value (sd ln {a.dpd_per_series})', flush=True)
    for spec in (x for x in a.hw_group.split(',') if x):          # --hw-group: parameters shared by a group of Series
        gname, members, keys = spec.split(':')
        ex = {RF.legacy_name(kv.split('=')[0]): tuple(float(x) for x in kv.split('=')[1].split(':'))
              for kv in a.extra.split(',') if kv}
        own0 = {}                                              # the members' own start values (their priors)
        for sk in members.split('+'):
            RF.set_group(LABEL_HW.get(sk, sk), gname)
            for k in list(HW_FREE):                            # the group's value replaces the Series' own one
                if k.partition('@')[0] in {RF.legacy_name(x) for x in keys.split('+')} and k.endswith('@' + LABEL_HW.get(sk, sk)):
                    del HW_FREE[k]
                    # ... also in the start set: a Series' own "name@series" entry overrides the group's (cycle_model.for_hw),
                    # so a left-over own start value would pin the parameter and leave the group's value without effect
                    own0.setdefault(k.partition('@')[0], start.pop(k, None))
                    RF.PARAMS.pop(k, None)                     # (else the fit pins it at the parameter's default)
        for k in (RF.legacy_name(x) for x in keys.split('+')):
            start[k + '@' + gname] = own0.get(k) if own0.get(k) is not None else start.get(k, RF.PARAMS[k][0])
            RF.PARAMS[k + '@' + gname] = RF.PARAMS[k]
            HW_FREE[k + '@' + gname] = ex.get(k, FREE.get(k, (RF.PARAMS[k][1], RF.PARAMS[k][2])))
        print(f'parameter group {gname}: Series {members} share {keys}', flush=True)
    if area:
        for sk, A in area.items():
            if sk not in series_list:                        # a type only named in --uaw-area: its area all the same
                hwn = LABEL_HW.get(sk, sk)
                RF.register_hardware(hwn, {**RF.HARDWARE.get(hwn, {}), 'plate_hex_area_m2': A}, RF.SERIES_OF.get(hwn))
        k0 = start.get('plate_hex_water_ua_kw_per_k', RF.PARAMS['plate_hex_water_ua_kw_per_k'][0]) / area.get(a.series, 1.0)
        RF.PARAMS['plate_hex_ua_per_area_kw_per_k_m2'] = (k0, 0.3 * k0, 3.0 * k0, 'log')
        start['plate_hex_ua_per_area_kw_per_k_m2'] = k0
        for k in [k for k in HW_FREE if k.startswith('plate_hex_water_ua_kw_per_k@')]:
            del HW_FREE[k]
        print(f'plate exchanger from spec: area {area} m2, kplate start {k0:.3f} kW/K/m2', flush=True)
    if a.multi:
        print('generalized model:', {sk: RF.HARDWARE[LABEL_HW.get(sk, sk)] for sk in series_list}, 'per hardware:',
              sorted(HW_FREE), flush=True)
    from . import tables as TB
    t_models = [m for sk in series_list for m in SERIES[sk]['models']]
    TABLE_ALL.clear()
    TABLE_ALL['panasonic'] = TB.panasonic_points(t_models)
    try:                                                      # fetched only for table rounds (HP KEYMARK site)
        if a.tables or a.resid:
            TABLE_ALL['keymark'] = TB.keymark_points(t_models, a.cache)
    except Exception as e:                                    # no Keymark data here (offline, not fetched): reported
        print(f'keymark: not available ({e})', flush=True)
    for src in TABLE_ALL:
        print(f'tables {src}: {len(TABLE_ALL[src])} points for ' + ', '.join(sorted({x["model"] for x in TABLE_ALL[src]})), flush=True)
    TABLE_FIT.clear()
    TABLE_HELD.clear()
    for src in (x for x in a.tables.split(',') if x):
        if not TABLE_ALL.get(src):
            raise SystemExit(f'--tables {src}: no points for these Models')
        TABLE_FIT[src] = TABLE_ALL[src]
        if a.table_holdout > 1:                              # every k-th point per Model held out (scored apart)
            cnt, held = {}, set()
            for j, pt in enumerate(TABLE_ALL[src]):
                cnt[pt['model']] = cnt.get(pt['model'], 0) + 1
                if cnt[pt['model']] % a.table_holdout == 0:
                    held.add(j)
            TABLE_HELD[src] = held
            TABLE_FIT[src] = [pt for j, pt in enumerate(TABLE_ALL[src]) if j not in held]
            print(f'tables {src}: {len(held)} of {len(TABLE_ALL[src])} points held out', flush=True)
    TABLE_FIT['weight'] = a.table_weight
    OPTS['no_oem'] = a.no_oem
    import datetime as _dtu
    _ts = lambda v: _dtu.datetime.fromisoformat(v).replace(tzinfo=_dtu.timezone.utc).timestamp()
    win = {}                                                  # sid → (from, until) dates: the registry, then --unit-until
    for sid in units:
        f_, u_ = REG.window(sid)
        if f_ or u_:
            win[sid] = (f_, u_)
    for k, v in (x.split(':') for x in a.unit_until.split(',') if x):
        win[int(k)] = (win.get(int(k), (None, None))[0], v)
    REPORT.clear()
    for sid in units:
        r = REGU.get(sid) or {}
        REPORT[sid] = {'status': r.get('status', 'unregistered') + (' (included by the round)' if sid in forced else ''),
                       'reason': r.get('reason', ''), 'revisit': r.get('revisit'), 'label': hw_of[sid],
                       'window': {'from': win.get(sid, (None, None))[0], 'until': win.get(sid, (None, None))[1],
                                  'data_from': a.data_from or None}}
    raws = {}
    for sid in units:
        t_dl = time.time()
        paths = oem.fetch(sid, a.cache, interval=a.interval, offline=a.offline)
        if a.data_from:                                      # only months from this one (the cache may hold older ones)
            paths = [x for x in paths if os.path.basename(x).split('_')[-1][:7] >= a.data_from]
        if not paths:
            raise SystemExit(f'no data for unit {sid} at {a.interval} s' + (' in the cache' if a.offline else ''))
        raws[sid] = [dict(r, hw=LABEL_HW.get(hw_of[sid], hw_of[sid])) for r in oem.steady_rows(paths, RF.CW, interval=a.interval)]
        if a.air == 'weather':                               # the weather archive's air instead of the unit's sensor
            raws[sid] = [dict(r, out=r['wxT']) for r in raws[sid] if r.get('wxT') is not None]
        rep = REPORT[sid]
        rep['cleaning'] = oem.CLEAN_LOG.get(sid, {})
        rep['rows_steady'] = len(raws[sid])
        if sid in win:
            f_, u_ = win[sid]
            raws[sid] = [r for r in raws[sid] if (not f_ or r['ts'] >= _ts(f_)) and (not u_ or r['ts'] < _ts(u_))]
            print(f'unit {sid}: window {f_ or "..."} to before {u_ or "..."}: {len(raws[sid])} of {rep["rows_steady"]} rows', flush=True)
        rep['rows_window'] = len(raws[sid])
        days = sorted({int(r['ts'] // 86400) for r in raws[sid]})
        rep['days_with_rows'] = len(days)
        if days:
            span = sum(1 for d in range(days[0], days[-1] + 1)
                       if time.gmtime(d * 86400).tm_mon in (10, 11, 12, 1, 2, 3, 4))
            rep['coverage'] = round(len(days) / max(1, span), 3)     # heating days with steady rows / heating days spanned
            rep['first'], rep['last'] = (time.strftime('%Y-%m-%d', time.gmtime(d * 86400)) for d in (days[0], days[-1]))
        if a.max_unit_rows and len(raws[sid]) > a.max_unit_rows:   # memory: every k-th row (time order kept)
            k = -(-len(raws[sid]) // a.max_unit_rows)
            raws[sid] = raws[sid][::k]
            print(f'unit {sid}: every {k}th row kept (--max-unit-rows {a.max_unit_rows}): {len(raws[sid])}', flush=True)
        print(f'  data {a.interval} s ready in {time.time() - t_dl:.0f} s', flush=True)
        print(f'unit {sid} ({SERIES[hw_of[sid]]["oem"].get(sid)}, {hw_of[sid]}): {len(raws[sid])} steady rows', flush=True)
    fitraws, valraws = {}, {}
    cut = None
    if a.test_from:
        import datetime as _dt
        cut = _dt.datetime.fromisoformat(a.test_from).replace(tzinfo=_dt.timezone.utc).timestamp()
        RESID['t0'] = cut
    for sid in units:
        r = raws[sid] if cut is None else [x for x in raws[sid] if x['ts'] < cut]
        if a.days and r:
            import random
            # N consecutive *heating days* (days with steady rows; summers and gaps skipped), placed by the seed
            days = sorted({int(x['ts'] // 86400) for x in r})
            nd = max(1, int(a.days))
            i0 = random.Random(a.seed * 1000 + sid).randrange(0, max(1, len(days) - nd + 1))
            keep = set(days[i0:i0 + nd])
            r = [x for x in r if int(x['ts'] // 86400) in keep]
            outs = [x['out'] for x in r]
            print(f'unit {sid}: {len(keep)} heating days from {time.strftime("%Y-%m-%d", time.gmtime(days[i0] * 86400))} '
                  f'to {time.strftime("%Y-%m-%d", time.gmtime(days[min(len(days), i0 + nd) - 1] * 86400))}: {len(r)} steady rows, '
                  f'outdoor {min(outs):.0f}..{max(outs):.0f} °C', flush=True)
        if cut is not None:                                  # fit before the date, validate from it (a true hold-out)
            src = raws[sid]
            if a.score_interval and a.score_interval != a.interval:   # the common test set at the score interval
                sp = oem.fetch(sid, a.cache, interval=a.score_interval, offline=a.offline)
                if not sp:
                    raise SystemExit(f'no data for unit {sid} at the score interval {a.score_interval} s')
                src = [dict(x, hw=hw_of[sid]) for x in oem.steady_rows(sp, RF.CW, interval=a.score_interval)]
                if a.air == 'weather':
                    src = [dict(x, out=x['wxT']) for x in src if x.get('wxT') is not None]
            valraws[sid] = [x for x in src if x['ts'] >= cut]
            print(f'unit {sid}: fit on {len(r)} rows before {a.test_from}, test on {len(valraws[sid])} rows from it', flush=True)
        fitraws[sid] = r
    hold = {int(x) for x in a.holdout.split(',') if x} | (REG.holdouts() & set(units))   # the registry's held-out units too
    for sid in hold & set(units):
        print(f'unit {sid}: held out (scored only, level 1)', flush=True)
        fitraws[sid] = []
    for sk in series_list:
        if sk != a.series and all(u in hold for u in units if hw_of[u] == sk):
            for k in [k for k in HW_FREE if k.endswith('@' + LABEL_HW.get(sk, sk))]:
                del HW_FREE[k]                               # an unseen type: its prior sizes and its manual constants only
            print(f'hardware {sk}: all units held out, prior sizes', flush=True)
    if a.stratify:
        fitted = [s for s in units if fitraws[s]]
        grp = {s: RF.SERIES_OF.get(LABEL_HW.get(hw_of[s], hw_of[s]), LABEL_HW.get(hw_of[s], hw_of[s])) for s in fitted}
        STRATA.clear()
        for g in sorted(set(grp.values())):
            mem = [s for s in fitted if grp[s] == g]
            budget = round(a.rows * len(mem) / len(fitted))
            pool = [(s, r) for s in mem for r in fitraws[s]]
            take, rep = stratified_rows(pool, budget, 'hz' in a.stratify, a.seed, 0.5 if 'soft' in a.stratify else 0.0)
            STRATA[g] = rep
            print(f'stratified rows {g} (units {mem}, budget {budget}): ' + ', '.join(
                f'{b} {n0}->{n1}' for b, (n0, n1) in rep.items()), flush=True)
            for s in mem:
                fitraws[s] = [r for (u, r) in take if u == s]
        OPTS['stratified'] = True
    for sid in units:                                         # the units report: rows used, per temperature bin
        rep = REPORT[sid]
        rep['held_out'] = sid in hold
        rep['rows_fit'] = len(fitraws[sid])
        rep['rows_test'] = len(valraws.get(sid, []))
        rep['fit_rows_by_bin'] = {name: sum(lo <= r['out'] < hi for r in fitraws[sid]) for lo, hi, name in STRAT_BINS}
        rep['stratified'] = bool(a.stratify)
    if a.eval:                                               # --eval: the result file's parameters, no fit
        with open(a.eval) as f:
            ev = json.load(f)
        start.update(RF.from_legacy(ev['params']))
        for sid, v in (ev.get('validation_pooled') or {}).items():
            for g, fac in ((v or {}).get('unit_heat_factors') or {}).items() if isinstance(v, dict) else ():
                start[FIT.FACTOR_KEY + g] = fac
        a.outer = 0
        print(f'eval: {a.eval} ({sum(k.startswith(FIT.FACTOR_KEY) for k in start)} unit heat factors), no fit', flush=True)
    if a.table_defrost:
        start.setdefault(TB_DEFROST, RF.PARAMS[TB_DEFROST][0])
    jobs = [('pooled', [fitraws[s] for s in units], start, a.rows, a.outer, a.iters, a.unit_gain, units)]   # one unit + gain: the local level calibration
    if a.per_unit:
        jobs += [(str(s), [fitraws[s]], start, max(200, a.rows // 2), a.outer, a.iters, False, [s]) for s in units]
    extra = {RF.legacy_name(kv.split('=')[0]): tuple(float(x) for x in kv.split('=')[1].split(':'))   # old names accepted
             for kv in a.extra.split(',') if kv}
    jobs = [j + (extra, a.seed, [valraws.get(int(u), raws[int(u)]) for u in j[7]] if (a.days or a.test_from) else None) for j in jobs]
    t0 = time.time()
    res = None
    _PAR['n'] = max(1, a.par)
    if a.no_flowcal:                                         # the flow calibration factor was removed (ADR-0003): accepted, no effect
        print('note: --no-flowcal has no effect any more (no flow calibration factor)', flush=True)
    OPTS['newton'] = a.newton
    OPTS['direct'] = a.direct
    EDGE.update(share=max(0.0, min(1.0, a.edge_weight)), hz=a.edge_hz, air=a.edge_air)
    if EDGE['share'] > 0:
        print(f"edge weighting: {EDGE['share']:.0%} of each unit's sample from Hz >= {EDGE['hz']:g} or outdoor < {EDGE['air']:g} C", flush=True)
    _W['huber'] = a.huber
    FLOOR['sigma'], FLOOR['air'] = a.hz_floor, a.hz_floor_air
    if a.hz_floor > 0:
        global HZ_FLOOR
        HZ_FLOOR = ser.get('hz_min')
        if HZ_FLOOR is None:
            raise SystemExit(f'--hz-floor: series {a.series} has no documented minimum frequency (series.py hz_min); '
                             'find that point for this type first')
        print(f'hz floor: series {a.series} minimum {HZ_FLOOR} Hz', flush=True)
    if a.par > 1 or a.profile:
        a.workers = 1                                        # in-job parallelism / profiling: the fits one by one
    prof = None
    if a.profile:
        import cProfile
        prof = cProfile.Profile(); prof.enable()
    if a.workers > 1 and len(jobs) > 1:
        try:
            with ProcessPoolExecutor(max_workers=min(a.workers, len(jobs))) as ex:
                res = list(ex.map(fit_set, jobs))
        except (PermissionError, OSError) as e:              # e.g. a container without semaphores: run them one by one
            print('parallel run not available here:', e, '- sequential', flush=True)
    if res is None:
        res = [fit_set(j) for j in jobs]
    if prof:
        prof.disable()
        import io, pstats
        sio = io.StringIO(); pstats.Stats(prof, stream=sio).sort_stats('tottime').print_stats(25); print(sio.getvalue()[:6000])
    sample = {name: st.pop('_sample', None) for name, p, c, st in res}
    resid = {name: st.pop('_resid', None) for name, p, c, st in res}
    param_se = {name: st.pop('_se', None) for name, p, c, st in res}
    out = {name: {'params': p, 'cost': c, 'validation': st} for name, p, c, st in res}
    import platform
    doc = {'start': a.start, 'air': a.air, 'huber': a.huber, 'direct': a.direct, 'newton': a.newton, 'par': a.par, 'iters': a.iters, 'outer': a.outer, 'seed': a.seed, 'days': a.days, 'rows': a.rows, 'unit_gain': bool(a.unit_gain), 'series': a.series, 'stage': 2, 'interval_s': a.interval, 'score_interval_s': a.score_interval or a.interval, 'test_rows': {str(u): len(valraws.get(u, [])) for u in units}, 'python': platform.python_implementation() + ' ' + platform.python_version(), 'built': time.strftime('%Y-%m-%d %H:%M'), 'fit_seconds': round(time.time() - t0),
           'params': out['pooled']['params'], 'param_se': param_se.get('pooled'),
           'dpd_per_series': {'sd_ln': a.dpd_per_series, 'priors': LOG_PRIORS} if LOG_PRIORS else None, 'free_in_stage': sorted({**FREE, **extra}), 'fan_rated': ser['fan_rated'],
           'freq_steps': ser['freq_steps'], 'units': {str(s): SERIES[hw_of[s]]['oem'].get(s) for s in units},
           'hardware': {str(s): hw_of[s] for s in units}, 'hardware_constants': RF.HARDWARE,
           'validation_pooled': out['pooled']['validation'],
           'strata': {g: {b: list(v) for b, v in rep.items()} for g, rep in STRATA.items()},
           'units_report': {str(k): v for k, v in REPORT.items()},
           'fit_sample': sample.get('pooled'),   # per outdoor bin: rows, distinct hours and days (effective size)
           'tables_fitted': sorted(k for k in TABLE_FIT if k != 'weight'), 'table_weight': a.table_weight, 'no_oem': a.no_oem,
           'table_scores': {src: TB.score(RF, out['pooled']['params'], pts, lambda hw: RF.SERIES_OF.get(hw, hw))
                            for src, pts in TABLE_ALL.items() if pts},   # every source, fitted or not (cross-check)
           'table_points': {src: len(pts) for src, pts in TABLE_ALL.items()},
           'table_scores_held': {src: TB.score(RF, out['pooled']['params'], [TABLE_ALL[src][j] for j in sorted(h)],
                                               lambda hw: RF.SERIES_OF.get(hw, hw)) for src, h in TABLE_HELD.items() if h},
           'resid': resid.get('pooled'),
           'keymark_provenance': KM.PROVENANCE if TABLE_ALL.get('keymark') else {},
           'per_unit': {k: v for k, v in out.items() if k != 'pooled'},
           'sources': st1['sources'] + [f"{oem.ATTRIBUTION}; systems {', '.join(map(str, units))}; winters from Nov 2024; "
                                        '5-minute averages, steady space-heating rows, compressor frequency inferred from the '
                                        'electricity with the model']}
    if a.plan_units:                                         # the plan way round, on (held-out) units' month
        from . import physplan
        import json as _j
        doc['plan_eval'] = {}
        for u in (int(x) for x in a.plan_units.split(',')):
            g = (doc['validation_pooled'].get(str(u)) or {}).get('unit_heat_factor') if u in units else None
            t_p = time.time()
            doc['plan_eval'][str(u)] = r_ = physplan.evaluate(RF, HY, doc['params'] | {k: v for k, v in RF.defaults().items() if k not in doc['params']}, u, a, g)
            print(f'plan {u} (unit heat factor {g}, {time.time() - t_p:.0f} s):', _j.dumps(r_), flush=True)
    print(f"fit time {doc['fit_seconds']} s on {doc['python']}", flush=True)
    saved = core.save_model(a.name or f'{a.series}_stage2', doc)
    print('saved', saved)
    md = units_report_md(a.name or f'{a.series}_stage2', REPORT, STRATA)
    if a.resid:                                              # the residual analysis: held-out rows and the table grid
        sof = lambda hw: RF.SERIES_OF.get(hw, hw)
        pp = out['pooled']['params']
        doc['resid_tables'] = {src: RESIDM.table_grid(RF, pp, pts, sof, TABLE_HELD.get(src)) for src, pts in TABLE_ALL.items() if pts}
        md += '\n' + RESIDM.markdown(a.name or f'{a.series}_stage2', doc['resid'] or {'per_series': {}, 'per_unit': {}, 'flags': []},
                                     {f'{src} {s}': v for src, d in doc['resid_tables'].items() for s, v in d.items()})
        core.save_model(a.name or f'{a.series}_stage2', doc)
    with open(os.path.splitext(saved)[0] + '_units.md', 'w', encoding='utf-8') as f:
        f.write(md)
    if os.environ.get('GITHUB_STEP_SUMMARY'):                # the job summary on GitHub Actions
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
            f.write(md + '\n')
    for k, v in out.items():
        print(k, {q: v['params'].get(q) for q in sorted({**FREE, **extra})}, v['validation'])


if __name__ == '__main__':
    main()
