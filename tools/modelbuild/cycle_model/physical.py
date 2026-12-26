"""The physical cycle model (trial, 25 Dec 2026): one steady refrigeration cycle, every part a physical quantity, worked out
for many points at once (NumPy). A parameter set with "model": "physical" is solved with this instead of model.power().

  compressor   mass flow = displacement x Hz x suction density x volumetric efficiency (av, cv: the re-expansion);
               electricity = isentropic work / e0 x (1 + e1 ln2(r / r0)) + w0 + w1 Hz/50: best at pressure ratio r0
  casing       heat loss: lam x electricity + us x (condensing temperature + 20 K - outdoor)
  condenser    UA = uc (flow)^uca (heat)^ucq; liquid leaves asc K above the return water
  evaporator   air side UA = ue x air_<code> x (fan speed)^uea, sensible and latent; the refrigerant side ur
  defrosts     on average, as heat lost: d x frost rate x ramp below 0 C over fw K; fan fan0 x (speed)^3

The set carries what belongs to its Models: refrigerant, displacement_m3, fan_rpm {code: [[Hz, rpm], ..]}, air {code: factor}.
"""
from __future__ import annotations

import functools
import json

import numpy as np

CW_KW = 4.186 / 60.0          # kW per (l/min · K)
T_LO, T_STEP = -45.0, 0.5     # °C: the saturation table
T_HI = {'R410A': 67.0, 'R32': 73.0, 'R290': 90.0}      # °C: below the critical point
R_MIN, ROUND_K = 1.3, 3.0     # the least pressure ratio the compressor works against, reached gradually over ± this (K)
SH = np.array([0., .5, 1, 2, 3, 5, 8, 12, 18, 25, 35, 50, 70, 95])    # K: the superheat table


class Refrigerant:
    """Saturated and superheated vapour on a table (CoolProp), interpolated for whole arrays."""

    def __init__(self, name: str):
        import CoolProp.CoolProp as CP
        self.T = np.arange(T_LO, T_HI[name], T_STEP)
        k = self.T + 273.15
        self.p = CP.PropsSI('P', 'T', k, 'Q', 1, name) / 1e3
        self.hl = CP.PropsSI('H', 'T', k, 'Q', 0, name) / 1e3

        def table(out: str) -> np.ndarray:
            cols = [CP.PropsSI(out, 'T', k, 'Q', 1, name)]
            cols += [CP.PropsSI(out, 'T', k + x, 'P', self.p * 1e3, name) for x in SH[1:]]
            return np.stack(cols, 1)
        self.h2, self.r2, self.s2 = table('H') / 1e3, table('D'), table('S') / 1e3

    def ps(self, t):
        return np.interp(t, self.T, self.p)

    def ts(self, p):
        return np.interp(p, self.p, self.T)

    def hliq(self, t):
        return np.interp(t, self.T, self.hl)

    def at(self, tab, t, sh):
        """A table's value at saturation temperature t and superheat sh."""
        t, sh = np.broadcast_arrays(np.asarray(t, float), np.asarray(sh, float))
        y = np.clip((t - T_LO) / T_STEP, 0, len(self.T) - 1.001)
        i = y.astype(int)
        f = y - i
        x = np.clip(sh, 0, SH[-1] - 1e-6)
        j = np.clip(np.searchsorted(SH, x, 'right') - 1, 0, len(SH) - 2)
        g = (x - SH[j]) / (SH[j + 1] - SH[j])
        return (tab[i, j] * (1 - g) + tab[i, j + 1] * g) * (1 - f) + (tab[i + 1, j] * (1 - g) + tab[i + 1, j + 1] * g) * f

    def isentropic(self, te, sh, tc):
        """kJ/kg: the isentropic work from suction (te, sh) to the condensing pressure."""
        s1 = self.at(self.s2, te, sh)
        lo = np.zeros(np.shape(s1))
        hi = lo + SH[-1]
        for _ in range(22):
            m = (lo + hi) / 2
            below = self.at(self.s2, tc, m) < s1
            lo, hi = np.where(below, m, lo), np.where(below, hi, m)
        return self.at(self.h2, tc, (lo + hi) / 2) - self.at(self.h2, te, sh)


refrigerant = functools.lru_cache(maxsize=None)(Refrigerant)


def _psat(t):
    return .6112 * np.exp(np.where(t >= 0, 17.62 * t / (243.12 + t), 22.46 * t / (272.62 + t)))


def _humidity(t, rh=1.0):
    p = rh * _psat(t)
    return .622 * p / (101.3 - p)


def is_physical(path: str) -> bool:
    with open(path, encoding='utf-8') as f:
        return json.load(f).get('model') == 'physical'


def load(path: str) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def solve(doc: dict, code: str, hz, air, ret, rh, lpm, passes: int = 80) -> dict:
    """The steady state at arrays of frequency, outdoor °C, return water °C, humidity (0..1) and flow l/min: q (kW heat
    with the defrosts taken off), p (kW: compressor with inverter + fan), te, tc (°C) and ok (it settled)."""
    p, ref = doc['params'], refrigerant(doc['refrigerant'])
    f, ta, ti, rh, lpm = (np.array(v) for v in np.broadcast_arrays(*(np.asarray(v, float) for v in (hz, air, ret, rh, lpm))))
    cw = lpm * CW_KW
    fan = np.interp(f, *zip(*doc['fan_rpm'][code]))
    ge = p['ue'] * doc.get('air', {}).get(code, 1.0) * (np.maximum(fan, 50) / 520) ** p['uea']
    wa, sh, top = _humidity(ta, rh), p['sh'], ref.T[-1] - 1.5
    te, tc = ta - 6., np.minimum(ti + 7., top)
    q = doc['displacement_m3'] * f * ref.at(ref.r2, te, sh) * 250.
    move = np.full(f.shape, np.inf)
    for _ in range(passes):
        pe = ref.ps(te)
        tmin = ref.ts(pe * R_MIN)                   # hot air with cold water: the compressor still works against this
        lift = np.clip(tc - tmin + ROUND_K, 0, 2 * ROUND_K)
        tw = np.maximum(tc, tmin + lift ** 2 / (4 * ROUND_K))
        r = ref.ps(tw) / pe
        ev = np.clip(p['av'] - p['cv'] * (r ** (1 / 1.15) - 1), .3, 1.05)
        m = doc['displacement_m3'] * f * ref.at(ref.r2, te, sh) * ev
        work = m * ref.isentropic(te, sh, tw)
        e = work / p['e0'] * (1 + p['e1'] * np.log(r / p['r0']) ** 2) + p['w0'] + p['w1'] * f / 50
        loss = p['lam'] * e + p['us'] * np.maximum(tc + 20 - ta, 0)
        hs, hl = ref.at(ref.h2, te, sh), ref.hliq(np.minimum(ti + p['asc'], tc - .3))
        q = .5 * q + .5 * (m * (hs - hl) + np.maximum(e - loss, .3 * work))
        qe = m * (hs - hl)
        ua = p['uc'] * (cw / .7) ** p['uca'] * (np.maximum(q, .05) / 3.) ** p['ucq']
        ex = np.exp(np.clip(ua / cw, .01, 30))
        tcn = np.clip((ex * (ti + q / cw) - ti) / (ex - 1), ti + .2, top)
        ts = te + qe / p['ur']
        lat = np.maximum(wa - _humidity(ts), 0) * 2500 / 1.006 * (1 + .13 * np.clip(-ts, 0, 1))
        slope = 1 + np.where(wa > _humidity(ts), (_humidity(ts + .5) - _humidity(ts - .5)) * 2500 / 1.006, 0)
        ten = np.clip(te - (qe - ge * ((ta - ts) + lat)) / (ge * slope), -42, ta + 5)
        dte, dtc = .45 * (ten - te), .5 * (tcn - tc)
        te, tc, move = te + dte, tc + dtc, np.maximum(np.abs(dte), np.abs(dtc))
        if np.max(move) < 1e-4:
            break
    ts = te + qe / p['ur']
    frost = np.maximum(wa - _humidity(ts), 0) * 1000 * np.clip(-ts / p['fw'], 0, 1)
    return {'q': q * (1 - np.minimum(.5, p['d'] * frost)), 'p': e + p['fan0'] * (np.maximum(fan, 0) / 520) ** 3, 'te': te, 'tc': tc,
            'ok': (move < .02) & (tc < top - 1e-3) & (te > -41.9)}


def grid(doc: dict, code: str, hzs, air: float, rets, rh: float, lpm: float, cop_cap: float | None) -> dict:
    """{(ret, hz): (heat kW, Map electricity kW)} of one slab of a map, NaN where nothing settled; the COP cap as point()'s."""
    r, h = (v.ravel() for v in np.meshgrid(rets, hzs, indexing='ij'))
    s = solve(doc, code, h, air, r, rh, lpm)
    ok = s['ok'] & np.isfinite(s['q']) & (s['q'] > 0) & (s['p'] > 0)
    q = np.where(ok, s['q'], np.nan)
    e = np.where(ok, np.maximum(s['p'], q / cop_cap) if cop_cap else s['p'], np.nan)
    return {(a, b): (float(c), float(d)) for a, b, c, d in zip(r.tolist(), h.tolist(), q, e)}
