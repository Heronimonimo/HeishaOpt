"""Manufacturer tables as fit points for the model build: the Panasonic service-manual tables (reference_tables_data.py,
plus SUPPLEMENT below for Models the extractor has no table for) and HP KEYMARK data (keymark.py, fetched at build
time). One point: a Model's heat (kW) and electricity (kW) at an outdoor and a water-out temperature, with its return
temperature, flow and fan; 'hw' is the Model (cycle_model.for_hw resolves its Series).

    pts = panasonic_points(models)          # full load (capacity tables, EN 14511 conditions: ΔT 5 K)
    pts = keymark_points(models, cache)     # EN 14825 part-load bins (declared capacity, COPd)
"""
from __future__ import annotations

from . import core

# Tables not in reference_tables_data.py (that file is generated from service-manual PDFs by
# tools/extract_capacity_tables.py; these came from other sources and carry theirs). cap / pin W:
# [outdoor row][water-out column]; None: not given.
SUPPLEMENT = {
    'WXG09ME5': {
        'name': 'WH-WXG09ME5 (T-CAP M, 9 kW), rating frequency',
        'source': 'Panasonic service manual PCZ2503004CE p.299 (heating capacity table, rating frequency; read from the '
                  'manualslib text view, columns by position: medium confidence)',
        'water': [25, 35, 45, 55],
        'outdoor': [-20, -15, -7, 2, 7],
        'cap': [[7900, 8200, 7900, 7600], [9000, 9000, 9000, 9000], [9000, 9000, 9000, 9000], [8800, 9000, 9000, 9000],
                [9000, 9000, 9000, 9000]],
        'pin': [[2940, 3340, 3990, 4760], [2740, 3300, 3970, 4480], [2260, 2610, 3350, 3830], [1950, 2360, 2910, 3540],
                [1240, 1720, 2300, 2780]],
    },
    'WXG12ME8': {
        'name': 'WH-WXG12ME8 (T-CAP M, 12 kW), EN 14511 rated points',
        'source': 'Panasonic T-CAP M product sheet (French), EN 14511: A7/W35 12.00 kW COP 5.06, A7/W55 3.23, '
                  'A2/W35 3.54, A2/W55 2.42, A-7/W35 3.00, A-7/W55 2.17',
        'water': [35, 55],
        'outdoor': [-7, 2, 7],
        'cap': [[12000, 12000], [12000, 12000], [12000, 12000]],
        'pin': [[4000, 5530], [3390, 4959], [2372, 3715]],
    },
    'WXG16ME8': {
        'name': 'WH-WXG16ME8 (T-CAP M, 16 kW), EN 14511 rated points',
        'source': 'Panasonic T-CAP M product sheet (French), EN 14511: A7/W35 16.00 kW COP 4.89, A7/W55 3.20, '
                  'A2/W35 3.30, A2/W55 2.37, A-7/W35 2.53, A-7/W55 1.97',
        'water': [35, 55],
        'outdoor': [-7, 2, 7],
        'cap': [[16000, 16000], [16000, 16000], [16000, 16000]],
        'pin': [[6324, 8122], [4848, 6751], [3272, 5000]],
    },
}
# Models with the same performance as one above (Panasonic catalogue 2025/26 p.57 and the T-CAP M sheet: the 1-phase
# ME5 and the 3-phase ME8 of a size have the same capacity and COP)
SUPPLEMENT['WXG09ME8'] = {**SUPPLEMENT['WXG09ME5'], 'name': 'WH-WXG09ME8 (as the WXG09ME5)',
                          'source': SUPPLEMENT['WXG09ME5']['source'] + '; the ME8 as the ME5 (catalogue: same performance)'}
SUPPLEMENT['WXG12ME5'] = {**SUPPLEMENT['WXG12ME8'], 'name': 'WH-WXG12ME5 (as the WXG12ME8)',
                          'source': SUPPLEMENT['WXG12ME8']['source'] + '; the ME5 as the ME8 (same performance)'}
_CAT = core.load_module('reference_tables_data').TABLES.get('WXG12ME8')
if _CAT:   # the full catalogue table (p.122) of the ME8 replaces its 6 EN 14511 points for the ME5 too
    SUPPLEMENT['WXG12ME5'] = {**_CAT, 'name': 'WH-WXG12ME5 (as the WXG12ME8, catalogue p.122)',
                              'source': 'Panasonic Aquarea catalogue 2025/26 p.122 (WXG12ME8); the ME5 as the ME8 (same performance)'}
# The WXG09ME8 / WXG12ME8 / WXG16ME8 use the catalogue tables in reference_tables_data (they take precedence over SUPPLEMENT).
HEAT_MAX_OUT = 15.0          # °C: warmer table rows are outside the heating range (as start_values)


def fan_rated(model: str) -> float | None:
    HC = core.load_module('hardware_config')
    m = HC.load_models().get(model) or {}
    v = HC.value(m.get('fan_rated_rpm'))
    return float(v) if v else None


def panasonic_points(models, warm_only: bool = False) -> list[dict]:
    """The full-load table points of these Models (service manual, else SUPPLEMENT): ΔT 5 K, the rated fan speed.
    warm_only drops the points at or below 2 °C (their values include defrost)."""
    T = {**core.load_module('reference_tables_data').TABLES}
    pts = []
    for mdl in models:
        t = T.get(mdl) or SUPPLEMENT.get(mdl)
        if not t:
            continue
        fan = fan_rated(mdl) or 520.0
        for i, o in enumerate(t['outdoor']):
            if o > HEAT_MAX_OUT or (warm_only and o <= 2):
                continue
            for j, w in enumerate(t['water']):
                c, pin = t['cap'][i][j], t['pin'][i][j]
                if c and pin:
                    pts.append({'src': 'panasonic', 'model': mdl, 'hw': mdl, 'out': float(o), 'water': float(w),
                                'cap': c / 1000.0, 'pin': pin / 1000.0, 'ret': w - 5.0,
                                'lpm': c / 1000.0 / (4.18 * 5) * 60, 'fan': fan})
    return pts


def keymark_points(models, cache: str) -> list[dict]:
    """The HP KEYMARK EN 14825 bins of these Models (keymark.py; fetched at build time, never committed)."""
    from . import keymark
    return keymark.points(models, cache)


TABLE_DEFROST = 'table_defrost_loss_share'   # a fit round's parameter (joint_fit --table-defrost), not the cycle model's


def defrost_factor(p: dict, t_out: float) -> float:
    """A table point's electricity relative to the steady cycle: the rating integrates the defrosts (EN 14511 / 14825),
    the steady model and the OEM rows (defrost minutes dropped) do not. 1 + d·w(T), w a triangle peaking at +1 °C
    (wettest frost) and 0 at +8 and -6 °C."""
    d = p.get(TABLE_DEFROST, 0.0)
    return 1.0 + d * max(0.0, 1.0 - abs(t_out - 1.0) / 7.0) if d else 1.0


def residual_pct(RF, p: dict, pt: dict) -> float | None:
    """The model's electricity at the point's heat, against the point's (%), with the pump's EN 14511 share."""
    from .cycle_fit import DP_INT_KPA, Q_NOM, PUMP_ETA
    q = RF.for_hw(p, pt.get('hw'))
    try:
        hz = RF.hz_for_heat(q, pt['cap'], pt['ret'], pt['lpm'], pt['out'], 85.0, pt.get('fan'))
        if hz is None:
            return None
        pw = RF.heating(q, hz, pt['ret'], pt['lpm'], pt['out'], 85.0, pt.get('fan')).power_kw
    except (OverflowError, ValueError, ZeroDivisionError):    # the cycle did not solve here
        return None
    if not pw > 0:                                            # the cycle did not solve (e.g. outside the fluid fit)
        return None
    pw = pw * defrost_factor(p, pt['out']) + DP_INT_KPA * (pt['lpm'] / Q_NOM) ** 1.85 * pt['lpm'] / 60000.0 / PUMP_ETA
    return 100.0 * (pw - pt['pin']) / pt['pin']


def score(RF, p: dict, pts: list[dict], series_of) -> dict:
    """Per Series: mean abs and mean signed residual (%) of these points, and how many could not be reached."""
    by = {}
    for pt in pts:
        e = residual_pct(RF, p, pt)
        s = by.setdefault(series_of(pt['hw']), {'e': [], 'miss': 0})
        if e is None:
            s['miss'] += 1
        else:
            s['e'].append(e)
    return {k: {'n': len(v['e']), 'abs_pct': round(sum(abs(x) for x in v['e']) / len(v['e']), 2) if v['e'] else None,
                'bias_pct': round(sum(v['e']) / len(v['e']), 2) if v['e'] else None, 'unreached': v['miss']}
            for k, v in by.items()}


# ------------------------------------------------------------------------------------------- the raw table as a model
def _leave_out(t: dict, held: set, out: float, water: float) -> dict | None:
    """A copy of table t without the held-out cells (held: {(out, water)}), the cell (out, water) refilled from its
    neighbours: the COP linear in the water temperature between the nearest cells of its row, else in the outdoor
    temperature between the nearest cells of its column, else extrapolated from the two nearest cells of its row (the
    capacity likewise). None: no neighbours to interpolate from."""
    xs, ys = list(t['outdoor']), list(t['water'])
    i, j = xs.index(out), ys.index(water)
    cap = [list(r) for r in t['cap']]
    pin = [list(r) for r in t['pin']]
    for (o, w) in held:
        if o in xs and w in ys:
            cap[xs.index(o)][ys.index(w)] = pin[xs.index(o)][ys.index(w)] = None

    def ok(a, b):
        return cap[a][b] and pin[a][b]

    def lin(x0, v0, x1, v1, x):
        return v0 + (v1 - v0) * (x - x0) / (x1 - x0)

    def est(cells, axis_val, x):
        (a0, b0, x0), (a1, b1, x1) = cells
        c = lin(x0, cap[a0][b0], x1, cap[a1][b1], x)
        k = lin(x0, cap[a0][b0] / pin[a0][b0], x1, cap[a1][b1] / pin[a1][b1], x)
        return c, k
    lo = [b for b in range(j - 1, -1, -1) if ok(i, b)]
    hi = [b for b in range(j + 1, len(ys)) if ok(i, b)]
    up = [a for a in range(i - 1, -1, -1) if ok(a, j)]
    dn = [a for a in range(i + 1, len(xs)) if ok(a, j)]
    if lo and hi:
        c, k = est(((i, lo[0], ys[lo[0]]), (i, hi[0], ys[hi[0]])), 'w', water)
    elif up and dn:
        c, k = est(((up[0], j, xs[up[0]]), (dn[0], j, xs[dn[0]])), 'o', out)
    elif len(lo) >= 2:
        c, k = est(((i, lo[1], ys[lo[1]]), (i, lo[0], ys[lo[0]])), 'w', water)
    elif len(hi) >= 2:
        c, k = est(((i, hi[0], ys[hi[0]]), (i, hi[1], ys[hi[1]])), 'w', water)
    else:
        return None
    if not (c > 0 and k > 0):
        return None
    cap[i][j], pin[i][j] = c, c / k
    return {**t, 'cap': cap, 'pin': pin}


def raw_residual_pct(pt: dict, held: dict) -> float | None:
    """The raw reference table as the integration runs a Model without a fitted model (unitmap.TableUnit: the table's
    COP at the effective air with the Series' table grouping, the COP slope above the anchor and the default low-output
    gain) at a table point: its electricity at the point's heat against the point's (%). A Panasonic point is scored
    without itself and the other held-out cells of its table (held: {model: {(out, water)}}), refilled from its
    neighbours (_leave_out), so the score is out of sample like the fit's; HP KEYMARK points are not in the table."""
    T = core.load_module('reference_tables_data').TABLES
    UM = core.load_module('unitmap')
    m = pt['model']
    t = T.get(m) or SUPPLEMENT.get(m)
    if not t:
        return None
    use = t
    if pt['src'] == 'panasonic':
        use = _leave_out(t, held.get(m, set()) | {(pt['out'], pt['water'])}, pt['out'], pt['water'])
        if use is None:
            return None
    had, old = m in T, T.get(m)
    T[m] = use                                                 # the Series grouping finds tables by identity
    try:
        e = UM.TableUnit(use).by_heat(pt['cap'], pt['out'], pt['water'])[1]
    except (OverflowError, ValueError, ZeroDivisionError):
        e = None
    finally:
        if had:
            T[m] = old
        else:
            del T[m]
    return None if not e or e <= 0 else 100.0 * (e - pt['pin']) / pt['pin']
