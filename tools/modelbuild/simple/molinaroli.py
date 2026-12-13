"""The rolling-piston compressor of Molinaroli et al. (2017) as the Simple model's compressor (--comp moli): a cross-check
of the η_vol / η_is formula, not a candidate model.

    L. Molinaroli, C. Joppolo, S. De Antonellis (2017), "A semi-empirical model for hermetic rolling piston
    compressors", International Journal of Refrigeration 79, 226-237, doi:10.1016/j.ijrefrig.2017.04.015

Reimplemented from the paper's equations as coded in VCLibPy (RWTH Aachen EBC, BSD-3-Clause), unmerged branch
27-additional_compressor_models, vclibpy/components/compressors/rolling_piston_Molinaroli_2017.py; no code copied.
Properties from CoolProp (CI only: pip install CoolProp), its bicubic tables over the Helmholtz equation of state.

The compressor (suction state 'suc' → 1 → 3 → 4 → discharge):
  suction heating     h1 = h_suc + ε_suc·cp_suc·(T_w − T_suc),  ε = 1 − exp(−NTU),  NTU = UA_suc/(ṁ cp)·(ṁ/ṁ_ref)^0.8
  mixing (state 3)    ṁ_3·h3 = ṁ_suc·h1 + ṁ_leak·h4,  ṁ_3 = ρ3·V_IC·f = ṁ_suc + ṁ_leak
  compression         isentropic 3 → 4 to the internal pressure p4 (above the discharge pressure: over-compression)
  leakage             nozzle A_tot from state 4 along the isentrope s3 to max(p_suc, critical pressure)
  discharge valve     nozzle A_dis from state 4 to max(p_dis, critical pressure): ṁ_suc = ρ_thr·A_dis·√(2(h4 − h_thr))
  discharge cooling   h_dis = h4 − ε_dis·cp5·(T5 − T_w)  (state 5: p_dis, h4)
  shell energy        α_loss·W_int + W_loss_ref·(f/f_ref)² + Q_dis − Q_suc − UA_amb·(T_w − T_amb)^1.25 = 0
  electricity         P = W_int + W_loss,  W_int = ṁ_3·(h4 − h3)
Five unknowns (ṁ_suc, T_w, h1, p4, h3): solved here as T_w (outer, regula falsi on the shell balance) around a fixed
point of ṁ_suc / ṁ_leak / h3 with p4 from the valve equation (inner), instead of VCLibPy's 5-D least squares; the
closure of all five equations is checked by residuals().

Parameters (--comp moli): compressor B of the paper scaled by displacement (linear, s = V / 16.11 cm³): UA_suc 16.05,
UA_dis 13.96, UA_amb 0.36 W/K, ṁ_ref 0.0083 kg/s (fixed); fitted relative to B (scaled): mat = A_tot / (9.47e-9 m²·s),
mal = α_loss, mwl = W_loss_ref / (83 W·s) at 50 rps, mvic = V_IC / V (0.85-1.15); the discharge valve mad = A_dis in
mm² per s (fixed with --fix mad=V, or fitted). VCLibPy's A_dis default 86.1e-9 m² cannot pass the flow (its choked
capacity at a J's discharge state is about 1.5 g/s against 10-30 g/s delivered): read as 86.1 mm² (mad 86.1: no
over-compression to speak of) or fitted (the data's own over-compression).
"""
from __future__ import annotations

import math

B = {'ua_suc': 16.05, 'ua_dis': 13.96, 'ua_amb': 0.36, 'a_tot': 9.47e-9, 'a_dis': 1e-6, 'v_ic': 16.11e-6,
     'alpha': 0.16, 'w_ref': 83.0, 'm_ref': 0.0083, 'f_ref': 50.0}
T0 = 273.15
CP_NAME = {'R32': 'R32', 'R290': 'n-Propane', 'R410A': 'R410A'}
BOUNDS = {'mat': (0.02, 300.0), 'mal': (0.0, 0.6), 'mwl': (0.0, 6.0), 'mvic': (0.85, 1.15), 'mad': (0.05, 200.0)}


class Props:
    """CoolProp properties (SI): bicubic tables where available, else the equation of state. p, s → h by Newton on
    (p, h) (∂s/∂h at constant p = 1/T), so only (p, h), (p, T) and saturation inputs are needed."""

    def __init__(self, fluid: str, backend: str = 'BICUBIC&HEOS'):
        import CoolProp.CoolProp as CP
        self.CP = CP
        name = CP_NAME.get(fluid, fluid)
        try:
            self.a = CP.AbstractState(backend, name)
            self.a.update(CP.PT_INPUTS, 1e6, 330.0)
            self.backend = backend
        except Exception:                                  # noqa: BLE001 - no tables: the equation of state
            self.a = CP.AbstractState('HEOS', name)
            self.backend = 'HEOS'
        self.sat = CP.AbstractState('HEOS', name)
        self.eos = CP.AbstractState('HEOS', name)        # (p, T) inputs
        self.tcrit = self.sat.T_critical()
        try:
            self.a.update(CP.PT_INPUTS, 1e6, 330.0)
            self.a.cvmass()
            self.has_cv = True
        except Exception:                                  # noqa: BLE001
            self.has_cv = False
        self._ps_cache: dict = {}

    def psat(self, t_k):
        self.sat.update(self.CP.QT_INPUTS, 1.0, t_k)
        return self.sat.p()

    def hl_sat(self, t_k):
        self.sat.update(self.CP.QT_INPUTS, 0.0, t_k)
        return self.sat.hmass()

    def pt(self, p, t_k):
        a = self.eos
        a.update(self.CP.PT_INPUTS, p, t_k)
        return a.hmass(), a.rhomass(), a.smass(), a.cpmass()

    def ph(self, p, h):
        a = self.a
        a.update(self.CP.HmassP_INPUTS, h, p)
        return a.T(), a.rhomass(), a.smass(), a.cpmass()

    def ps(self, p, s, h0):
        """(h, ρ, γ) at (p, s), starting from h0."""
        a, CP = self.a, self.CP
        h = h0
        for _ in range(8):
            a.update(CP.HmassP_INPUTS, h, p)
            ds = s - a.smass()
            h += a.T() * ds
            if abs(ds) < 1e-5:
                break
        a.update(CP.HmassP_INPUTS, h, p)
        g = a.cpmass() / a.cvmass() if self.has_cv else 1.2
        return h, a.rhomass(), g


_P: dict = {}
# (p, T) inputs always on the equation of state: the bicubic tables' (p, T) states were wrong for R290 (13 Dec 2026,
# SVM1L: suction density 36.7 instead of 3.8 kg/m3 at Te -30 C, liquid enthalpies off by up to 70 kJ/kg); their (p, h)
# states matched. prop_check lists any state where the tables and the equation of state still differ.
BACKEND = 'BICUBIC&HEOS'


def props(fluid: str, backend: str = 'BICUBIC&HEOS') -> Props:
    if (fluid, backend) not in _P:
        _P[(fluid, backend)] = Props(fluid, backend)
    return _P[(fluid, backend)]


def scaled(par, v_disp):
    """The compressor's parameters (SI) from the fitted factors: compressor B scaled by displacement."""
    s = v_disp / B['v_ic']
    return {'ua_suc': B['ua_suc'] * s, 'ua_dis': B['ua_dis'] * s, 'ua_amb': B['ua_amb'] * s, 'a_dis': B['a_dis'] * s * par.get('mad', 86.1),
            'm_ref': B['m_ref'] * s, 'f_ref': B['f_ref'],
            'a_tot': B['a_tot'] * s * par.get('mat', 1.0), 'alpha': par.get('mal', B['alpha']),
            'w_ref': B['w_ref'] * s * par.get('mwl', 1.0), 'v_ic': v_disp * par.get('mvic', 1.0)}


def _eps(ua, m, cp, m_ref):
    if m <= 1e-9:
        return 1.0
    return 1.0 - math.exp(-min(50.0, ua / (m * cp) * (m / m_ref) ** 0.8))


def _crit(g):
    return (2.0 / (g + 1.0)) ** (g / (g - 1.0))


_WARM: dict = {}


def solve(P: Props, c: dict, pe, pc, t_suc, f, t_amb, warm=None):
    """The operating point: dict of ṁ_suc, ṁ_leak, T_w, h1, h3, p4, h4, h_dis, T_dis, P_el (W) and the suction state;
    f in rev/s, temperatures in K, pressures in Pa."""
    h_s, rho_s, s_s, cp_s = P.pt(pe, t_suc)
    h_is, _, _ = P.ps(pc, s_s, h_s + 60e3)
    t_is = P.ph(pc, h_is)[0]
    st = dict(warm or {})
    m = st.get('m', 0.9 * rho_s * c['v_ic'] * f)
    ml = st.get('ml', 0.0)
    x4 = st.get('x4', 0.03)                     # ln(p4 / p_dis)
    h4 = st.get('h4')

    def inner(tw):
        nonlocal m, ml, x4, h4
        for _ in range(40):
            e = _eps(c['ua_suc'], m, cp_s, c['m_ref'])
            h1 = h_s + e * cp_s * (tw - t_suc)
            h3 = h1 if (h4 is None or ml <= 0) else (m * h1 + ml * h4) / (m + ml)
            _, rho3, s3, _ = P.ph(pe, h3)
            m3 = rho3 * c['v_ic'] * f
            m_new = max(1e-4 * m3, m3 - ml)
            # the valve: p4 with ρ_thr·A_dis·√(2(h4 − h_thr)) = ṁ_suc (flow² about linear in ln(p4/p_dis))
            hg = h4 if h4 is not None else h_is
            for _k in range(40):
                p4 = pc * math.exp(x4)
                h4n, rho4, g = P.ps(p4, s3, hg)
                hg = h4n
                pt = max(pc, p4 * _crit(g))
                ht, rhot, _ = P.ps(pt, s3, h4n)
                fl = rhot * c['a_dis'] * math.sqrt(2.0 * max(0.0, h4n - ht))
                r = m_new / fl if fl > 0 else 4.0
                if abs(r - 1.0) < 1e-6:
                    break
                x4 *= min(4.0, max(0.25, r * r))
                x4 = min(3.0, max(1e-7, x4))
            h4 = h4n
            ptl = max(pe, p4 * _crit(g))
            htl, rhotl, _ = P.ps(ptl, s3, h4)
            ml_new = rhotl * c['a_tot'] * math.sqrt(2.0 * max(0.0, h4 - htl))
            done = abs(m_new - m) < 1e-7 * m3 and abs(ml_new - ml) < 1e-7 * m3
            m, ml = m_new, ml_new
            if done:
                break
        return h1, h3, m3, p4

    def resid(tw):
        h1, h3, m3, p4 = inner(tw)
        w_int = m3 * (h4 - h3)
        w_loss = c['alpha'] * w_int + c['w_ref'] * (f / c['f_ref']) ** 2
        t5, _, _, cp5 = P.ph(pc, h4)
        e = _eps(c['ua_dis'], m, cp5, c['m_ref'])
        h_dis = h4 - e * cp5 * (t5 - tw)
        dt = tw - t_amb
        q_amb = math.copysign(c['ua_amb'] * abs(dt) ** 1.25, dt)
        r = w_loss + m * (h4 - h_dis) - m * (h1 - h_s) - q_amb
        return r / max(1.0, w_int), dict(m=m, ml=ml, tw=tw, h1=h1, h3=h3, m3=m3, p4=p4, h4=h4, h_dis=h_dis,
                                          w_int=w_int, w_loss=w_loss, p_el=w_int + w_loss)

    # T_w: regula falsi (Illinois) on the shell balance, falling with T_w
    a = st.get('tw', 0.5 * (t_suc + t_is))
    ra, _ = resid(a)
    b = a + (8.0 if ra > 0 else -8.0)
    rb, sb = resid(b)
    n = 0
    while ra * rb > 0 and n < 20:
        a, ra = b, rb
        b = b + (15.0 if rb > 0 else -15.0)
        rb, sb = resid(b)
        n += 1
    side = 0
    best = sb
    for _ in range(40):
        if abs(b - a) < 0.02 or ra * rb > 0:
            break
        c_ = b - rb * (b - a) / (rb - ra)
        rc, sc = resid(c_)
        best = sc
        if abs(rc) < 1e-6:
            break
        if rc * rb < 0:
            a, ra = b, rb
            side = 0
        else:
            if side == 1:
                ra *= 0.5
            side = 1
        b, rb = c_, rc
    out = best
    out['t_dis'] = P.ph(pc, out['h_dis'])[0]
    out.update(h_s=h_s, rho_s=rho_s, s_s=s_s, h_is=h_is, f=f)
    if warm is not None:
        warm.update(m=out['m'], ml=out['ml'], x4=math.log(out['p4'] / pc), h4=out['h4'], tw=out['tw'])
    return out


def residuals(P: Props, c: dict, pe, pc, t_suc, f, t_amb, o) -> list:
    """The five equations at a solution o (relative): suction heat, valve flow, compressor flow, mixing, shell energy."""
    h_s, _, _, cp_s = P.pt(pe, t_suc)
    _, rho3, s3, _ = P.ph(pe, o['h3'])
    h4, _, g = P.ps(o['p4'], s3, o['h4'])
    m, ml = o['m'], o['ml']
    pt = max(pc, o['p4'] * _crit(g))
    ht, rhot, _ = P.ps(pt, s3, h4)
    m_valve = rhot * c['a_dis'] * math.sqrt(2.0 * max(0.0, h4 - ht))
    m3 = rho3 * c['v_ic'] * f
    e = _eps(c['ua_suc'], m, cp_s, c['m_ref'])
    t5, _, _, cp5 = P.ph(pc, h4)
    ed = _eps(c['ua_dis'], m, cp5, c['m_ref'])
    h_dis = h4 - ed * cp5 * (t5 - o['tw'])
    w_int = m3 * (h4 - o['h3'])
    w_loss = c['alpha'] * w_int + c['w_ref'] * (f / c['f_ref']) ** 2
    dt = o['tw'] - t_amb
    q_amb = math.copysign(c['ua_amb'] * abs(dt) ** 1.25, dt)
    return [(o['h1'] - h_s - e * cp_s * (o['tw'] - t_suc)) / 1e3, m / m_valve - 1.0, m3 / (m + ml) - 1.0,
            (m3 * o['h3'] - m * o['h1'] - ml * h4) / (m3 * 1e3),
            (w_loss + m * (h4 - h_dis) - m * (o['h1'] - h_s) - q_amb) / w_int]


# ---- the Simple model's hooks (model.py with OPT['comp'] == 'moli') ----------------------------------------------

def _point(par, v9, te, tc, f, ta, sh, key=None):
    P = props(v9.SERIES_FLUID, BACKEND)
    c = scaled(par, v9.V)
    pe, pc = P.psat(te + T0), P.psat(min(tc, P.tcrit - T0 - 2.0) + T0)
    rps = max(3.0, f * par.get('hzs', v9.HZS))
    warm = _WARM.setdefault(key, {}) if key is not None else None
    return P, c, pe, pc, solve(P, c, pe, pc, te + sh + T0, rps, ta + T0, warm)


def cycle(par, v9, te, tc, f, tl, ta, sh):
    """(heat kW per Hz, compressor electricity kW per Hz) as model.cycle: heat to the water ṁ_suc·(h_dis − h_liquid)."""
    key = (round(te), round(tc), round(f / 5.0), round(ta / 3.0))
    P, c, pe, pc, o = _point(par, v9, te, tc, f, ta, sh, key)
    hl = P.hl_sat((tc - v9.SC if tl is None else tl) + T0)
    return o['m'] * (o['h_dis'] - hl) / 1e3 / f, o['p_el'] / 1e3 / f


def discharge_temp(par, v9, te, tc, f, ta, sh):
    return _point(par, v9, te, tc, f, ta, sh)[4]['t_dis'] - T0


def datasheet(par, v9, ds):
    """(cooling kW, input kW) at the Series' compressor datasheet point (ambient 35 °C)."""
    P = props(v9.SERIES_FLUID, BACKEND)
    c = scaled(par, v9.V)
    pe, pc = P.psat(ds['te'] + T0), P.psat(ds['tc'] + T0)
    o = solve(P, c, pe, pc, ds['te'] + ds['sh'] + T0, ds['rps'], 35.0 + T0)
    return o['m'] * (o['h_s'] - P.hl_sat(ds['tl'] + T0)) / 1e3, o['p_el'] / 1e3


def _tc_at_ratio(P, te, r):
    pt = P.psat(te + T0) * r
    lo, hi = te, P.tcrit - T0 - 0.5
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if P.psat(mid + T0) < pt else (lo, mid)
    return 0.5 * (lo + hi)


def diagnostics(par, v9, sh=5.0, ta=7.0) -> dict:
    """The checks the owner asked for (13 Dec 2026): η_vol (delivered / swept at the suction density; GMCC map at
    Te −10 / Tc 60: 0.86-0.88), the leak share of the gross flow at 30 rps, r 7, Te −10, the peak of the overall
    isentropic efficiency (ṁ·Δh_is / P) over the pressure ratio at 30/60/90 rps (Te −10 and 0), the discharge
    temperature at Te −10 / Tc 60, and the closure of the five equations."""
    P = props(v9.SERIES_FLUID, BACKEND)
    c = scaled(par, v9.V)
    out = {'props_backend': P.backend, 'params_si': {k: (float(f'{v:.4g}')) for k, v in c.items()}}

    def run(te, tc, f):
        pe, pc = P.psat(te + T0), P.psat(tc + T0)
        return pe, pc, solve(P, c, pe, pc, te + sh + T0, f, ta + T0)

    ve, td, clos = {}, {}, []
    for f in (30.0, 60.0, 90.0):
        pe, pc, o = run(-10.0, 60.0, f)
        ve[f] = round(o['m'] / (o['rho_s'] * v9.V * f), 3)
        td[f] = round(o['t_dis'] - T0, 1)
        clos.append(max(abs(v) for v in residuals(P, c, pe, pc, -10.0 + sh + T0, f, ta + T0, o)))
    out['vol_eff'] = {'te': -10.0, 'tc': 60.0, 'ratio': round(P.psat(60 + T0) / P.psat(-10 + T0), 2), 'model': ve,
                      'gmcc_band': [0.86, 0.88]}
    out['t_dis_te-10_tc60'] = td
    tc7 = _tc_at_ratio(P, -10.0, 7.0)
    pe, pc, o = run(-10.0, tc7, 30.0)
    out['leak_share_30rps_r7'] = round(o['ml'] / (o['m'] + o['ml']), 4)
    r0 = {}
    for te in (-10.0, 0.0):
        for f in (30.0, 60.0, 90.0):
            best = None
            rs = [math.exp(0.05 * k) for k in range(8, 42)]       # r 1.49 .. 8.2
            curve = []
            for r in rs:
                tc = _tc_at_ratio(P, te, r)
                if tc > P.tcrit - T0 - 3.0:
                    break
                pe, pc, o = run(te, tc, f)
                eta = o['m'] * (o['h_is'] - o['h_s']) / o['p_el']
                curve.append((r, eta))
            i = max(range(len(curve)), key=lambda k: curve[k][1])
            if 0 < i < len(curve) - 1:                            # parabola through the three around the maximum (ln r)
                (x0, y0), (x1, y1), (x2, y2) = [(math.log(r), e) for r, e in curve[i - 1:i + 2]]
                den = (y0 - 2 * y1 + y2)
                xm = x1 + 0.5 * 0.05 * (y0 - y2) / den if den else x1
                best = (round(math.exp(xm), 2), round(y1, 3))
            else:
                best = (round(curve[i][0], 2), round(curve[i][1], 3), 'at the edge')
            r0[f'te{int(te)}_{int(f)}rps'] = best
    out['eta_is_peak_r0'] = r0
    out['closure_max'] = float(f'{max(clos):.2g}')
    return out
