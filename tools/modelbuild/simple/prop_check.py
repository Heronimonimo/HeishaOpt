"""The property shortcuts of the Simple model's cycle() against CoolProp at the same states (owner, 13 Dec 2026; CI
only: pip install CoolProp). The saturation fits themselves are checked where they are made (refrigerant_props.py);
this checks what they do not cover:
  suction density   rho_v(Te) · T_sat / T_suc      (ideal-gas superheat)   vs  ρ(p_e, Te + SH)
  suction enthalpy  h_v(Te) + CPV · SH                                      vs  h(p_e, Te + SH)
  isentropic Δh     h_ps(p_c, s_v(Te) + CPV · ln(T_suc / T_sat)) − h_suc    vs  h(p_c, s(p_e, Te + SH)) − h(p_e, Te + SH)
  liquid enthalpy   h_l(Tc − SC or T_liquid)  (saturated)                   vs  h(p_c, T_liquid)  (subcooled)
over Te −30..15, Tc 20..70 (R32) / 20..82 (R290), SH 0..10 K; and the effect on heat and compressor electricity per Hz
at each set's table points (the states the set's own solve reaches), shipped vs exact (--props exact).

    python -m tools.modelbuild.simple.prop_check <series> --name X --sets a.json,b.json
"""
from __future__ import annotations

import argparse
import json
import math
import os

from . import model as M
from . import molinaroli as MO

T0 = 273.15
TC_MAX = {'R32': 70.0, 'R290': 82.0}


def _stat(v):
    a = [abs(x) for x in v]
    return {'n': len(v), 'max_abs_pct': round(max(a), 3), 'mean_abs_pct': round(sum(a) / len(a), 3),
            'mean_pct': round(sum(v) / len(v), 3), 'over_1pct': sum(1 for x in a if x > 1.0)}


def grid(fluid: str) -> dict:
    """The four shortcuts' relative errors (%) over the operating grid (CoolProp's equation of state)."""
    RF, CPV, SC = M.RF, M.CPV, M.SC
    X = MO.Props(fluid, backend='HEOS')
    err = {'rho_suc': [], 'h_suc': [], 'dh_is': [], 'h_liq': [], 'q_cond': []}
    worst = {}
    for te in range(-30, 16):
        pe = X.psat(te + T0)
        for sh in range(0, 11):
            ts = te + sh + T0
            h_s, rho, s_s, _ = X.pt(pe, ts) if sh > 0 else _satv(X, te)
            rho_m = RF.rho_v(te) * (te + T0) / ts
            hs_m = RF.h_v(te) + CPV * sh
            for tc in range(20, int(TC_MAX.get(fluid, 70.0)) + 1):
                if tc < te + 15:
                    continue
                pc = X.psat(tc + T0)
                h_is = X.ps(pc, s_s, h_s + 50e3)[0]
                dh = (h_is - h_s) / 1e3
                dh_m = RF.h_ps(RF.psat(tc), RF.s_v(te) + CPV * math.log(ts / (te + T0))) - hs_m
                hl = X.pt(pc, tc - SC + T0)[0] / 1e3
                hl_m = RF.h_l(tc - SC)
                qc = h_s / 1e3 + dh / 0.7 - hl                   # the condenser's heat per kg at η_is 0.7
                qc_m = hs_m + dh_m / 0.7 - hl_m
                e = {'rho_suc': 100 * (rho_m / rho - 1), 'h_suc': 100 * (hs_m - h_s / 1e3) / (h_s / 1e3 - hl),
                     'dh_is': 100 * (dh_m / dh - 1), 'h_liq': 100 * (hl_m - hl) / (h_s / 1e3 - hl),
                     'q_cond': 100 * (qc_m / qc - 1)}
                for k, v in e.items():
                    err[k].append(v)
                    if abs(v) > abs(worst.get(k, (0,))[0]):
                        worst[k] = (round(v, 3), te, tc, sh)
    return {k: {**_stat(v), 'worst_at_te_tc_sh': worst.get(k)} for k, v in err.items()}


def _satv(X, te):
    X.sat.update(X.CP.QT_INPUTS, 1.0, te + T0)
    return X.sat.hmass(), X.sat.rhomass(), X.sat.smass(), X.sat.cpmass()


def load_set(fn: str):
    sdoc = json.load(open(fn))
    models = sdoc['models']
    M.OPT.clear()
    M.OPT.update({'pmax': False, 'skip_low': False, 'min_floor': False, 'max_ceiling': False, 'max_penalty': False,
                  'fit_max_models': [], 'pin_max_models': [], 'coil_phys': False})
    M.OPT.update(sdoc.get('opt') or {})
    series = M.apply_series(M.series_of(models))
    return sdoc, models, series, M.load_params(fn), M.load_points(models), sdoc.get('xref', 5.0)


def per_hz(fn: str) -> dict:
    """Heat and compressor electricity per Hz, shipped vs exact, at the states the set's solve reaches per point."""
    sdoc, models, series, par, pts, xref = load_set(fn)
    X = MO.props(series['fluid'], 'HEOS')
    seen = []
    orig = M.cycle

    def rec(par_, te, tc, f, tl=None, ta=7.0):
        seen.append((te, tc, f, tl))
        return orig(par_, te, tc, f, tl, ta)
    M.cycle = rec
    out, bad = {}, []
    try:
        for x in pts:
            if x['src'] == 'cool':
                continue
            seen.clear()
            M.residuals(par, [x], xref)
            if not seen:
                continue
            te, tc, f, tl = seen[-1]
            q0, p0 = orig(par, te, tc, f, tl)
            comp = {b: _components(MO.props(series['fluid'], b), te, tc, par.get('sh', M.SH), tl)
                    for b in ('HEOS', 'BICUBIC&HEOS')}
            M.OPT['props'] = 'exact'                   # the pressure ratio of η_vol / η_is from CoolProp too
            try:
                q1, p1, _ = M._cycle_exact(X, par, te, tc, f, tl)
            finally:
                M.OPT.pop('props', None)
            grp = 'keymark' if x['src'] in ('kmod', 'kmin') else x['src']
            d = out.setdefault(grp, {'heat': [], 'elec': [], 'cop': []})
            d['heat'].append(100 * (q0 / q1 - 1))
            d['elec'].append(100 * (p0 / p1 - 1))
            d['cop'].append(100 * ((q0 / p0) / (q1 / p1) - 1))
            if abs(q0 / q1 - 1) > 0.05 or abs(p0 / p1 - 1) > 0.05 or \
                    abs(comp['BICUBIC&HEOS']['dh_is'] / comp['HEOS']['dh_is'] - 1) > 0.01:
                bad.append({'src': x['src'], 'model': x['model'], 'ta': x['ta'], 'tw': x['tw'], 'te': round(te, 2),
                            'tc': round(tc, 2), 'tl': None if tl is None else round(tl, 2), 'f': round(f, 1),
                            'heat_pct': round(100 * (q0 / q1 - 1), 2), 'elec_pct': round(100 * (p0 / p1 - 1), 2),
                            'shortcut': _components(None, te, tc, par.get('sh', M.SH), tl), **comp})
    finally:
        M.cycle = orig
    return {'series': series['series'], 'fluid': series['fluid'],
            'exact_backend': M.OPT.get('props_backend', 'HEOS'), 'bad_points': bad,
            'per_hz_shipped_vs_exact': {g: {k: _stat(v) for k, v in d.items()} for g, d in out.items()}}


def _components(X, te, tc, sh, tl):
    """The four state quantities (kJ/kg, kg/m3) from the shortcuts (X None) or from CoolProp backend X."""
    RF, CPV = M.RF, M.CPV
    tl_ = tc - M.SC if tl is None else tl
    ts = te + sh + T0
    if X is None:
        hs = RF.h_v(te) + CPV * sh
        return {'rho': round(RF.rho_v(te) * (te + T0) / ts, 3), 'h_suc': round(hs, 2),
                'dh_is': round(RF.h_ps(RF.psat(tc), RF.s_v(te) + CPV * math.log(ts / (te + T0))) - hs, 2),
                'h_liq': round(RF.h_l(tl_), 2)}
    try:
        pe, pc = X.psat(te + T0), X.psat(tc + T0)
        h_s, rho, s_s, _ = X.pt(pe, ts)
        h_is = X.ps(pc, s_s, h_s + 50e3)[0]
        return {'rho': round(rho, 3), 'h_suc': round(h_s / 1e3, 2), 'dh_is': round((h_is - h_s) / 1e3, 2),
                'h_liq': round(X.pt(pc, tl_ + T0)[0] / 1e3, 2), 'pe': round(pe), 'pc': round(pc)}
    except Exception as e:                               # noqa: BLE001
        return {'error': str(e)[:200]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--name', required=True)
    ap.add_argument('--sets', default='')
    a, _ = ap.parse_known_args()
    import CoolProp
    doc = {'study': 'prop_check', 'coolprop': CoolProp.__version__, 'grid': {}, 'sets': {}}
    sets = [s for s in a.sets.split(',') if s]
    for fn in sets:
        doc['sets'][os.path.basename(fn)] = per_hz(fn)
    for fl in sorted({v['fluid'] for v in doc['sets'].values()}):
        M.RF.use_fluid(fl)
        doc['grid'][fl] = grid(fl)
    os.makedirs('models', exist_ok=True)
    json.dump(doc, open(f'models/{a.name}.json', 'w'), indent=1)
    lines = [f"# {a.name}: cycle() property shortcuts vs CoolProp {doc['coolprop']}", '']
    for fl, g in doc['grid'].items():
        lines.append(f'## {fl} (relative error %, n/max/mean abs/mean/over 1 %, worst at Te, Tc, SH)')
        lines += [f"- {k}: {v['n']}/{v['max_abs_pct']}/{v['mean_abs_pct']}/{v['mean_pct']}/{v['over_1pct']} worst {v['worst_at_te_tc_sh']}"
                  for k, v in g.items()]
    for s, v in doc['sets'].items():
        lines.append(f'## {s}: per Hz shipped vs exact (%, n/max/mean abs/mean/over 1 %)')
        for g, d in v['per_hz_shipped_vs_exact'].items():
            lines.append(f'- {g}: ' + '  '.join(f"{k} {w['n']}/{w['max_abs_pct']}/{w['mean_abs_pct']}/{w['mean_pct']}/{w['over_1pct']}"
                                                for k, w in d.items()))
        lines.append(f"- exact backend {v['exact_backend']}; points over 5 % or tables vs EOS dh_is over 1 %: {len(v['bad_points'])}")
        lines += [f'  - {b}' for b in v['bad_points'][:40]]
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
