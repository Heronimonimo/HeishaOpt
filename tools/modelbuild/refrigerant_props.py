"""Refrigerant property fits for the pure-Python cycle model (cycle_model.py), from CoolProp (REFPROP-grade equations of
state, IIR reference state): the same function forms as the R32 set the integration shipped in refrigerant.py (now hardware/refrigerants/R32.yaml), so a new refrigerant is one
coefficient table. R32 is fitted too, as a check that the generator reproduces the shipped fits.

    python -m tools.modelbuild.refrigerant_props <series> --name X [--fluids R290,R32] [--yaml]   (CI: pip install CoolProp numpy)

--yaml writes tools/modelbuild/hw/hardware/refrigerants/<fluid>.yaml (one file per refrigerant, read by the
integration; never edited by hand) with a header: source and CoolProp version, date, valid range and the fits' errors.

Forms (x: °C / 70 for saturation; ln p / sc for tsat):
  lnp, hl, hv, sv, lnrho(sat. vapour): degree-7 polynomials in t/70 over −45..TMAX_C (R290 90, R410A 68, R32 72 °C)
  tsat: degree-7 in ln(p)/sc
  hps: h of superheated vapour from (p MPa, s − s0), total degree ≤ 4 (15 terms), p up to PMAX_MPA (the discharge)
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

from . import core

T0 = core.load_module('models.physics').T0_K   # 0 °C in K (physics.yaml)

IDX = [(i, j) for i in range(5) for j in range(5 - i)]


def _fit1(np, x, y, deg=7):
    A = np.vstack([x ** k for k in range(deg + 1)]).T
    c, *_ = np.linalg.lstsq(A, y, rcond=None)
    return c, float(np.max(np.abs(A @ c - y)))


def _fit2(np, a, b, y):
    A = np.vstack([a ** i * b ** j for i, j in IDX]).T
    c, *_ = np.linalg.lstsq(A, y, rcond=None)
    return c, float(np.max(np.abs(A @ c - y))), float(np.sqrt(np.mean((A @ c - y) ** 2)))


TMAX_C = {'R290': 90.0, 'R410A': 68.0, 'R32': 72.0}   # top of the saturation fits (°C); others 70. Critical points: R290
#   96.7, R410A 71.3, R32 78.1 °C. Real operation: condensing up to ~63 °C (R32, the J at 60 °C water), ~80 °C (R290,
#   the L/M at 75 °C water), ~60 °C (R410A at 55 °C water) plus the discharge line's drop above it.
PMAX_MPA = {'R290': 3.9, 'R410A': 4.8, 'R32': 5.0}   # top of the superheated (discharge) fits: condensing + the drop
SH_MAX_ERR = {'hps_kJkg': 1.5, 'tph_K': 1.5, 'hl': 1.5, 'hv': 1.5, 'lnp': 0.002, 'tsat_K': 0.2}   # the fit fails above these (max over the grid)


def fluid_table(fluid: str) -> dict:
    import numpy as np
    from CoolProp.CoolProp import PropsSI as P
    tmax = TMAX_C.get(fluid, 70.0)
    t = np.linspace(-45.0, tmax, 400)
    T = t + T0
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
    # superheated vapour at discharge pressures: from saturation at 10 °C up to PMAX_MPA (above the critical pressure:
    #   from 0.5 K above the critical temperature), superheat 0.5..90 K
    ps, ss, hs, ts = [], [], [], []
    pcrit, tcrit = P('Pcrit', fluid), P('Tcrit', fluid) - T0
    p_lo = P('P', 'T', 283.15, 'Q', 1, fluid)
    p_hi = PMAX_MPA.get(fluid, P('P', 'T', tmax - 5.0 + T0, 'Q', 1, fluid) / 1e6) * 1e6
    for p in np.linspace(p_lo, p_hi, 30):
        tc = P('T', 'P', p, 'Q', 1, fluid) - T0 if p < 0.995 * pcrit else tcrit
        for dt in np.linspace(0.5, 90.0, 40):
            Tx = tc + dt + T0
            ps.append(p / 1e6)
            hs.append(P('H', 'T', Tx, 'P', p, fluid) / 1e3)
            ss.append(P('S', 'T', Tx, 'P', p, fluid) / 1e3)
            ts.append(Tx - T0)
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
    cps = [P('C', 'T', te + T0 + sh, 'P', P('P', 'T', te + T0, 'Q', 1, fluid), fluid) / 1e3
           for te in np.linspace(-25, 15, 9) for sh in np.linspace(0.5, 10, 5)]
    out['cpv'] = round(float(np.mean(cps)), 3)
    hfg = lambda f: (P('H', 'T', 308.15, 'Q', 1, f) - P('H', 'T', 308.15, 'Q', 0, f)) / 1e3
    out['m_ref'] = round(0.012 * hfg('R32') / hfg(fluid), 5)
    out['p_range_MPa'] = [round(float(ps.min()), 3), round(float(ps.max()), 3)]
    out['check_failed'] = {k: round(err[k], 3) for k, lim in SH_MAX_ERR.items() if err[k] > lim}
    out['critical_C'] = round(P('Tcrit', fluid) - T0, 2)
    return {'coef': out, 'max_err': {k: round(v, 4) for k, v in err.items()}}


YAML_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'custom_components', 'wp_optimizer',
                        'hardware', 'refrigerants')
SAT_KEYS = (('lnp', 'log_saturation_pressure'), ('hl', 'liquid_enthalpy_kj_per_kg'), ('hv', 'vapour_enthalpy_kj_per_kg'),
            ('sv', 'vapour_entropy_kj_per_kg_k'), ('lnrho', 'log_vapour_density'))


def fluid_document(fluid: str, coef: dict, header: dict) -> dict:
    """The refrigerant file's content from a coefficient table (the form fluid_table() returns under 'coef')."""
    poly = lambda v: {'scale': float(v[0]), 'coefficients': [float(x) for x in v[1]]}
    return {
        'refrigerant': fluid,
        'header': header,
        'saturation_by_temperature_c': {name: poly(coef[k]) for k, name in SAT_KEYS},
        'saturation_temperature_by_log_pressure': poly(coef['tsat']),
        'superheated_enthalpy': {'entropy_offset_kj_per_kg_k': float(coef['s0']),
                                 'coefficients': [float(x) for x in coef['hps']]},
        'superheated_temperature': {'enthalpy_offset_kj_per_kg': float(coef['h0']),
                                    'coefficients': [float(x) for x in coef['tph']]},
        'suction_vapour_cp_kj_per_kg_k': float(coef['cpv']),
        'reference_mass_flow_kg_s': float(coef['m_ref']),
    }


def write_yaml(fluid: str, coef: dict, header: dict, directory: str = YAML_DIR) -> str:
    cfg = core.load_module('config')
    path = os.path.join(directory, fluid + '.yaml')
    os.makedirs(directory, exist_ok=True)
    text = ('# Generated by tools/modelbuild/refrigerant_props.py: do not edit by hand.\n'
            + cfg.dump(fluid_document(fluid, coef, header)))
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    return path


def check_r32(tab: dict) -> dict:
    """The shipped R32 fits (hardware/refrigerants/R32.yaml) against this generator's R32: max differences over the working range."""
    RF = core.load_module('cycle_model')
    core.load_module('hardware_config').register_all()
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
    ap.add_argument('--yaml', action='store_true', help='write hardware/refrigerants/<fluid>.yaml for each fluid')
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
    failed = {fl: t['coef']['check_failed'] for fl, t in doc['fluids'].items() if t['coef'].get('check_failed')}
    doc['check_failed'] = failed
    if a.yaml and not failed:
        for fl, tab in doc['fluids'].items():
            c = tab['coef']
            header = {'source': f"CoolProp {doc.get('coolprop', '?')} (REFPROP-grade equations of state, IIR reference state)",
                      'generated': time.strftime('%Y-%m-%d'), 'valid_range_c': [-45.0, TMAX_C.get(fl, 70.0)],
                      'valid_range_mpa': c['p_range_MPa'], 'max_error': tab['max_err']}
            print('wrote', write_yaml(fl, c, header), flush=True)
    doc['seconds'] = round(time.time() - t0)
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1)
    print('props: ' + json.dumps(doc))
    if failed:
        raise SystemExit(f'error check failed (limits {SH_MAX_ERR}): {failed}')


if __name__ == '__main__':
    main()
