"""Refrigerant property fits for the pure-Python cycle model (refrigerant.py), from CoolProp (REFPROP-grade equations of
state, IIR reference state): the same function forms as the R32 set in refrigerant.py, so a new refrigerant is one
coefficient table. R32 is fitted too, as a check that the generator reproduces the shipped fits.

    python -m tools.modelbuild.props <series> --name X [--fluids R290,R32]     (CI: pip install CoolProp numpy)

Forms (x: °C / 70 for saturation; ln p / sc for tsat):
  lnp, hl, hv, sv, lnrho(sat. vapour): degree-7 polynomials in t/70 over −45..70 °C (R290 −45..80)
  tsat: degree-7 in ln(p)/sc
  hps: h of superheated vapour from (p MPa, s − s0), total degree ≤ 4 (15 terms)
  tph: T of superheated vapour from (p MPa, (h − h0)/50), total degree ≤ 4
  cpv: mean cp of the suction vapour (te −25..15 °C, superheat 0..10 K)
  m_ref: the refrigerant mass flow carrying the same latent heat as R32 at 0.012 kg/s (35 °C), for the exchanger's
         refrigerant-side scaling (uar is quoted at that flow)
"""
from __future__ import annotations

import argparse
import json
import os
import time

IDX = [(i, j) for i in range(5) for j in range(5 - i)]


def _fit1(np, x, y, deg=7):
    A = np.vstack([x ** k for k in range(deg + 1)]).T
    c, *_ = np.linalg.lstsq(A, y, rcond=None)
    return c, float(np.max(np.abs(A @ c - y)))


def _fit2(np, a, b, y):
    A = np.vstack([a ** i * b ** j for i, j in IDX]).T
    c, *_ = np.linalg.lstsq(A, y, rcond=None)
    return c, float(np.max(np.abs(A @ c - y))), float(np.sqrt(np.mean((A @ c - y) ** 2)))


def fluid_table(fluid: str) -> dict:
    import numpy as np
    from CoolProp.CoolProp import PropsSI as P
    tmax = 80.0 if fluid == 'R290' else 70.0
    t = np.linspace(-45.0, tmax, 400)
    T = t + 273.15
    psat = np.array([P('P', 'T', x, 'Q', 0, fluid) for x in T]) / 1e6
    hl = np.array([P('H', 'T', x, 'Q', 0, fluid) for x in T]) / 1e3
    hv = np.array([P('H', 'T', x, 'Q', 1, fluid) for x in T]) / 1e3
    sv = np.array([P('S', 'T', x, 'Q', 1, fluid) for x in T]) / 1e3
    rv = np.array([P('D', 'T', x, 'Q', 1, fluid) for x in T])
    u = t / 70.0
    out, err = {}, {}
    for k, y in (('lnp', np.log(psat)), ('hl', hl), ('hv', hv), ('sv', sv), ('lnrho', np.log(rv))):
        c, e = _fit1(np, u, y)
        out[k] = [70.0, [float(v) for v in c]]
        err[k] = e
    lp = np.log(psat)
    sc = float(np.max(np.abs(lp)))
    c, e = _fit1(np, lp / sc, t)
    out['tsat'] = [sc, [float(v) for v in c]]
    err['tsat_K'] = e
    # superheated vapour at condensing pressures: tsat 10..(tmax − 5) °C, superheat 0.5..90 K
    ps, ss, hs, ts = [], [], [], []
    for tc in np.linspace(10.0, tmax - 5.0, 30):
        p = P('P', 'T', tc + 273.15, 'Q', 1, fluid)
        for dt in np.linspace(0.5, 90.0, 40):
            Tx = tc + dt + 273.15
            ps.append(p / 1e6)
            hs.append(P('H', 'T', Tx, 'P', p, fluid) / 1e3)
            ss.append(P('S', 'T', Tx, 'P', p, fluid) / 1e3)
            ts.append(Tx - 273.15)
    ps, ss, hs, ts = map(np.array, (ps, ss, hs, ts))
    s0 = round(float(np.mean(ss)), 1)
    h0 = round(float(np.mean(hs)) / 10.0) * 10.0
    c, e, rms = _fit2(np, ps, ss - s0, hs)
    out['hps'] = [float(v) for v in c]
    err['hps_kJkg'], err['hps_rms'] = e, rms
    c, e, rms = _fit2(np, ps, (hs - h0) / 50.0, ts)
    out['tph'] = [float(v) for v in c]
    err['tph_K'], err['tph_rms'] = e, rms
    out['s0'], out['h0'] = s0, h0
    cps = [P('C', 'T', te + 273.15 + sh, 'P', P('P', 'T', te + 273.15, 'Q', 1, fluid), fluid) / 1e3
           for te in np.linspace(-25, 15, 9) for sh in np.linspace(0.5, 10, 5)]
    out['cpv'] = round(float(np.mean(cps)), 3)
    hfg = lambda f: (P('H', 'T', 308.15, 'Q', 1, f) - P('H', 'T', 308.15, 'Q', 0, f)) / 1e3
    out['m_ref'] = round(0.012 * hfg('R32') / hfg(fluid), 5)
    out['p_range_MPa'] = [round(float(ps.min()), 3), round(float(ps.max()), 3)]
    out['critical_C'] = round(P('Tcrit', fluid) - 273.15, 2)
    return {'coef': out, 'max_err': {k: round(v, 4) for k, v in err.items()}}


def check_r32(tab: dict) -> dict:
    """The shipped R32 fits (refrigerant.py) against this generator's R32: max differences over the working range."""
    from . import core
    RF = core.load()[0]
    c = tab['coef']
    pol = lambda key, x: sum(k * (x / c[key][0]) ** i for i, k in enumerate(c[key][1]))
    d = {}
    for name, f, key in (('psat_rel', RF.psat, 'lnp'), ('h_l', RF.h_l, 'hl'), ('h_v', RF.h_v, 'hv'), ('s_v', RF.s_v, 'sv')):
        diffs = []
        for t in range(-40, 66, 5):
            a = f(t)
            b = pol(key, t)
            diffs.append(abs(a / 2.718281828 ** b - 1) if key == 'lnp' else abs(a - b))
        d[name] = round(max(diffs), 4)
    return d


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--name', required=True)
    ap.add_argument('--fluids', default='R290,R32')
    a, _ = ap.parse_known_args(argv)
    t0 = time.time()
    doc = {'what': 'refrigerant property fits (CoolProp)', 'built': time.strftime('%Y-%m-%d %H:%M'), 'fluids': {}}
    for fl in a.fluids.split(','):
        doc['fluids'][fl] = fluid_table(fl)
        print(fl, json.dumps(doc['fluids'][fl]['max_err']), 'cpv', doc['fluids'][fl]['coef']['cpv'],
              'm_ref', doc['fluids'][fl]['coef']['m_ref'], flush=True)
    if 'R32' in doc['fluids']:
        doc['r32_check_vs_shipped'] = check_r32(doc['fluids']['R32'])
        print('R32 vs shipped', doc['r32_check_vs_shipped'])
    try:
        import CoolProp
        doc['coolprop'] = CoolProp.__version__
    except Exception:
        pass
    doc['seconds'] = round(time.time() - t0)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)
    print('props: ' + json.dumps(doc))


if __name__ == '__main__':
    main()
