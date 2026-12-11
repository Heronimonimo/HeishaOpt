"""ADR-0005 prototype for one Series (J): does the three-part formulation (clean coil + icing/defrost + start/stop) work?
A feasibility study, not a model build: nothing here is shipped, the integration is unchanged.

Clean coil: the shipped cycle model (hardware/fitted_model.yaml) for the Silver variants, kept as it is; on top, per
1-minute row (live) or per simulated minute (tables):
  ice      (a) frost mass from moisture (airflow x (w_air - w_sat(coil surface)) while the surface is below 0 C, x beta x
               frost factor) / M_ice, or (b) a clock: integral of rate(Series, air, RH) dt (defrost_plan.RATE) x gamma x
               frost factor; reset at each observed defrost; normalised so the median ice at an observed defrost is 1
  coil     conductance / (1 + k_ice * ice) inside the cycle (cycle_model.heating(ice=...), ice_conductance_loss = k_ice)
  event    the defrost minutes: electricity P_def (measured, Series median) for the observed duration; heat taken back
           e0 + m_frost * L_fusion (m_frost: frost mass at the trigger)
  start    after a start / after a defrost: heat deficit a_q * exp(-t/tau_q) (kW) and electricity deviation
           a_p * exp(-t/tau_p) (share), separate for starts and defrost recoveries
  stop     after a stop, while the pump runs on: residual heat b * Q_last * exp(-t/tau_b)
  per unit heat factor (heat = model heat x hf) and frost factor (ice growth x ff)
Trigger: the Series' service-manual deice rule (hardware deice: pipe line, > 35 min heating, 3 min below; J: forced
after 3 h below 5 C) on the modelled coil temperature (the cycle's coil equation with the measured evaporator duty
Q - 0.9 (P - pump - fan) and the iced conductance). Live rows use the observed defrosts (decision 8); the interval
between defrosts predicted by the trigger is a second residual.
Tables: one simulated frost cycle per point (decision 7), heat and electricity averaged, no start/stop.
Weights: residual / uncertainty, Huber, each source scaled to a share of the total (decision 9).

The fit works on precomputed grids (frequency x ice) of the clean cycle per row / window / table point, so the
ADR-5 parameters are fitted with Levenberg-Marquardt without re-solving the cycle.

Scored on held-out time (from --test-from) and a held-out unit (--holdout-unit): hourly electricity (given the hour's
net heat) and heat (given its electricity), MAPE and energy bias by air band, against baseline A (DFQ: shipped J +
defrost_plan with per-unit level kA and defrost level L) and A0 (shipped J without a defrost term: what runs today).

--bronze: "J as Bronze" (ADR-0005 decision 13): J's clean coil fitted on its tables only (frost-cycle average), the
icing / event / start-stop parameters transferred from a donor Series fitted here on its own public live units (L),
physically scaled; per-unit factors learned from 3 weeks of data only. Compared with today's Bronze (table fit with
the integration's defrost model) and the Silver results.

Data: heatpumpmonitor.org (CC BY 4.0), aggregates only in the output. HP KEYMARK from the build cache, never committed.

    python -m tools.modelbuild.studies.adr5 J --units 159,548,607,731 --name X --driver a [--bronze --donor-units 644,648,405]
"""
from __future__ import annotations
from .. import oem_pump as OP

import argparse
import bisect
import datetime as D
import json
import math
import os
import random
import statistics as S
import time
from multiprocessing import Pool

from .. import core, oem_data as oem
from . import dfq

L_FUS = 334.0 / 3600.0            # kWh per kg of frost melted
XG = (0.0, 0.4, 1.0, 2.0, 3.0)    # x = k_ice * ice grid (cycle_model clamps ice at 3)
HZ_LO, HZ_HI = 10.0, 120.0
UNIT_MODEL = {159: 'MDC07J3E5', 548: 'MDC07J3E5', 607: 'MDC07J3E5', 731: 'MDC07J3E5',
              644: 'WDG05LE5', 648: 'WDG05LE5', 405: 'WDG07LE5'}
_G: dict = {}


def _ts(s: str) -> float:
    return D.datetime.fromisoformat(s).replace(tzinfo=D.timezone.utc).timestamp()


def _day(t: float) -> str:
    return D.datetime.fromtimestamp(t, D.timezone.utc).date().isoformat()


# ------------------------------------------------------------------------------------------------ clean-cycle grids
def _solve_pw(p, ret, lpm, air, rh, fan, pel):
    """The frequency whose clean power (+ pump) is pel (bisection); None outside."""
    RF, MH = _G['RF'], _G['MH']
    pump = OP.pump_kw(lpm)
    f = lambda hz: RF.heating(p, hz, ret, lpm, air, rh, fan).power_kw + pump - pel
    lo, hi = 12.0, 110.0
    try:
        if f(lo) > 0:
            return None
        while f(hi) < 0:
            return None
    except Exception:
        return None
    for _ in range(16):
        m = 0.5 * (lo + hi)
        try:
            v = f(m)
        except Exception:
            return None
        lo, hi = (m, hi) if v < 0 else (lo, m)
    return 0.5 * (lo + hi)


def _apower(args):
    """DFQ's _power with the parameters passed (the plan's way round, factor 1): kW electricity incl. the pump."""
    q, fT, lpm, air, rh, p = args
    RF, pump = _G['RF'], _G['MH'].pump_kw
    ret = fT - q / (RF.CW * max(0.5, lpm))
    try:
        hz = RF.hz_for_heat(p, q, ret, lpm, air, rh, hi=100.0)
        if hz is None:
            return None
        return RF.heating(p, hz, ret, lpm, air, rh, None).power_kw + pump(lpm)
    except (ValueError, OverflowError, ZeroDivisionError):
        return None


def _grid_task(a):
    """(key, grid): grid = (hz nodes, [[(P, Q, te) per x] per node]); the nodes around the frequency that meets the
    target (mode 'P': measured power incl. pump, 'Q': heat) on the clean coil."""
    key, p, ret, lpm, air, rh, fan, mode, target, mults = a
    RF = _G['RF']
    try:
        if mode == 'P':
            hz0 = _solve_pw(p, ret, lpm, air, rh, fan, target)
        else:
            hz0 = RF.hz_for_heat(p, target, ret, lpm, air, rh, fan, lo=12.0, hi=115.0)
    except Exception:
        hz0 = None
    if hz0 is None:
        return key, None
    nodes = sorted({round(min(HZ_HI, max(HZ_LO, hz0 * m)), 3) for m in mults})
    pk = dict(p, ice_conductance_loss=1.0)
    out = []
    for hz in nodes:
        row = []
        for x in XG:
            try:
                pt = RF.heating(pk, hz, ret, lpm, air, rh, fan, ice=x)
            except Exception:
                return key, None
            if not (pt.power_kw > 0 and pt.heat_kw > 0):
                return key, None
            row.append((pt.power_kw, pt.heat_kw, pt.t_evap))
        out.append(row)
    return key, (nodes, out, hz0)


def _xi(x):
    x = 0.0 if x < 0 else (3.0 if x > 3.0 else x)
    for i in range(4):
        if x <= XG[i + 1]:
            return i, (x - XG[i]) / (XG[i + 1] - XG[i])
    return 3, 1.0


def _at(gr, x, k):
    """The values k (0 P, 1 Q, 2 te) at each hz node for this x."""
    i, f = _xi(x)
    return [r[i][k] * (1 - f) + r[i + 1][k] * f for r in gr[1]]


def _hzval(nodes, vals, hz):
    """Piecewise-linear in hz (linear extrapolation at the ends)."""
    n = len(nodes)
    j = bisect.bisect_right(nodes, hz) - 1
    j = 0 if j < 0 else (n - 2 if j > n - 2 else j)
    h0, h1 = nodes[j], nodes[j + 1]
    return vals[j] + (vals[j + 1] - vals[j]) * (hz - h0) / (h1 - h0)


def _hzinv(nodes, vals, target):
    """The hz where the piecewise-linear vals (increasing) reach target; extrapolated, None if far outside."""
    n = len(nodes)
    for j in range(n - 1):
        if vals[j] <= target <= vals[j + 1] or (j == 0 and target < vals[0]) or (j == n - 2 and target > vals[-1]):
            dv = vals[j + 1] - vals[j]
            if dv <= 1e-9:
                return None
            hz = nodes[j] + (target - vals[j]) * (nodes[j + 1] - nodes[j]) / dv
            if hz < nodes[0] * 0.8 or hz > nodes[-1] * 1.2:
                return None
            return hz
    return None


# --------------------------------------------------------------------------------------------------- unit data
class Unit:
    """A unit's minutes as columns, with the states (event kind and minutes since, frost increments) and its defrost,
    stop and interval episodes."""


def wv(t, rh):
    """kg water per kg dry air."""
    RF = _G['RF']
    pw = rh / 100.0 * RF._pw(t)
    return 0.622 * pw / max(1.0, RF._PA - pw)


def prep_unit(sid, a, p, cond, rate_series, DP, MH, RF):
    paths = oem.fetch(sid, a.cache, interval=60, offline=True)
    R = oem.load(paths)
    ts = sorted(R)
    U = Unit()
    U.sid, U.p, U.cond = sid, p, cond
    from ..heaters import heater_minutes
    heater = set()
    for t in heater_minutes(R, ts):
        heater.update(range(int(t), int(t) + 660, 60))
    eps = dfq.defrost_episodes(R, ts)
    in_def = {}
    for k, (s, e) in enumerate(eps):
        for t in range(int(s), int(e), 60):
            in_def[t] = k
    air520 = p.get('coil_airflow_520rpm_m3_per_s', RF.AIR_520)
    # a rough power -> frequency map of this hardware (for the fan speed of the frost and trigger terms only)
    hzP = []
    for hz in (25.0, 45.0, 65.0):
        try:
            hzP.append((RF.heating(p, hz, 30.0, 15.0, 2.0, 85.0).power_kw, hz))
        except Exception:
            pass
    hz_of = lambda P: max(15.0, min(100.0, hzP[0][1] + (P - hzP[0][0]) * (hzP[-1][1] - hzP[0][1]) / max(0.1, hzP[-1][0] - hzP[0][0])))
    flat, kfr = p['coil_latent_share'], p.get('frost_latent_loss_share', 0.0)
    pipe_off = p.get('outside_pipe_sensor_offset_k', 0.0)
    HCm = core.load_module('hardware_config')
    cols = ('t', 'kind', 'P', 'Q', 'fT', 'rT', 'lpm', 'air', 'outu', 'rh', 'heat_', 'dhwn', 'evk', 'sev', 'ma', 'mb',
            'da', 'db', 'qe', 'g0', 'pon', 'clock', 'line', 'melt')
    for c in cols:
        setattr(U, c, [])
    last_on, start_t, ev_k, ev_t = None, None, -1, None
    ma = mb = 0.0
    clock = 0
    last_dhw = -1e18
    prev = None
    for t in ts:
        r = R[t]
        el = r.get('heatpump_elec')
        if el is None:
            continue
        P = el / 1000.0
        Q = (r.get('heatpump_heat') or 0.0) / 1000.0
        fT, rT = r.get('heatpump_flowT'), r.get('heatpump_returnT')
        air = r.get('wx_T')
        outu = r.get('heatpump_outsideT') if r.get('heatpump_outsideT') is not None else air
        if air is None or outu is None:
            prev = None
            continue
        rh = r.get('wx_rh') or 85.0
        dhw = (r.get('heatpump_dhw') or 0) > 0.01
        cool = (r.get('heatpump_cooling') or 0) > 0.01
        if dhw or cool:
            last_dhw = t
        gap = prev is None or t - prev > 180
        prev = t
        k_def = in_def.get(t)
        on = P > 0.2 or k_def is not None
        if k_def is not None:
            kind = 3
        elif cool:
            kind = 4
        elif on:
            kind = 2 if dhw else 1
        else:
            kind = 0
        if on:
            if last_on is None or t - last_on > 180 or gap:
                start_t = t
                if ev_t is None or ev_t < t:
                    ev_k, ev_t = 0, t
            last_on = t
        else:
            last_on = None
        fr = r.get('heatpump_flowrate')
        if fr is not None and 3 < fr < 60:
            lpm = fr
        elif fT is not None and rT is not None and fT - rT > 0.5 and Q > 0.3:
            lpm = Q / (4.18 / 60 * (fT - rT))
        else:
            lpm = 15.0
        pon = (fr is not None and fr > 3) or (fr is None and Q > 0.05)
        da = db = qe = g0 = 0.0
        melt = 1.0
        if kind in (1, 2):
            hz = hz_of(P)
            fan = RF.fan_of(hz, air)
            g0 = RF.coil_g(p, fan, air)
            fan_kw = p['fan_power_700rpm_kw'] * (fan / 700.0) ** 3
            qe = max(0.1, Q - 0.9 * max(0.0, P - OP.pump_kw(lpm) - fan_kw))
            te0 = RF._coil_te(air, rh, qe, g0, flat, kfr)
            ts_ = te0 + 1.0                          # the fin surface ~1 K above the refrigerant
            if ts_ < 0.0:
                wa, ws = wv(air, rh), wv(ts_, 100.0)
                if wa > ws:
                    vdot = air520 * max(0.2, fan / 520.0)
                    rho = 1.2754 * 273.15 / (air + 273.15)
                    c_air = vdot * rho * 1.006
                    da = min(1.0, g0 / c_air) * vdot * rho * (wa - ws) * 60.0   # kg per minute
            db = DP.rate(rate_series, air, rh) / 60.0
            ma += da
            mb += db
            clock += 1
        elif kind == 0 and air > 2.0:
            melt = math.exp(-1.0 / 20.0)            # an idle coil above 2 C sheds its frost (tau 20 min)
            ma *= melt
            mb *= melt
        line = HCm.deice_line(cond, outu) if cond.get('pipe_line_c') else -99.0
        for c, v in zip(cols, (t, kind, P, Q, fT, rT, lpm, air, outu, rh, t in heater, t - last_dhw < 600, ev_k,
                               (t - ev_t) / 60.0 if ev_t is not None else 1e9, ma, mb, da, db, qe, g0, pon, clock,
                               (line - pipe_off), melt)):
            getattr(U, c).append(v)
        if kind == 3:
            # the end of a defrost: reset the ice, recovery from here
            s, e = eps[k_def]
            if t + 60 >= e:
                ma = mb = 0.0
                clock = 0
                ev_k, ev_t = 1, e
    n = len(U.t)
    U.idx = {t: i for i, t in enumerate(U.t)}
    # defrost episodes
    U.eps = []
    prev_end = None
    for k, (s, e) in enumerate(eps):
        i0 = U.idx.get(int(s))
        i1 = U.idx.get(int(e) - 60)
        if i0 is None or i1 is None or i0 == 0:
            prev_end = None
            continue
        mins = range(i0, i1 + 1)
        E = sum(max(0.0, -U.Q[i]) for i in mins) / 60.0
        ep = {'t': s, 'i0': i0, 'i1': i1 + 1, 'D': (e - s) / 60.0, 'E': E, 'Pm': S.fmean(U.P[i] for i in mins),
              'ma': U.ma[i0 - 1], 'mb': U.mb[i0 - 1], 'clock': U.clock[i0 - 1], 'air': U.air[i0 - 1],
              'rh': U.rh[i0 - 1], 'outu': U.outu[i0 - 1], 'prev_end': prev_end,
              'heater': any(U.heat_[i] for i in mins)}
        U.eps.append(ep)
        prev_end = i1 + 1
    # stops: a space-heating run of >= 10 min ending; the 15 minutes after it while the compressor stays off
    U.stops = []
    run = 0
    for i in range(1, n):
        if U.kind[i - 1] == 1 and U.t[i] - U.t[i - 1] <= 120:
            run = run + 1 if i > 1 and U.kind[i - 2] == 1 else 1
        if U.kind[i] == 0 and U.kind[i - 1] == 1 and run >= 10 and not U.heat_[i] and not U.dhwn[i]:
            ql = S.fmean(U.Q[j] for j in range(i - 3, i))
            seq, E = [], 0.0
            for k in range(15):
                j = i + k
                if j >= n or U.kind[j] != 0 or U.t[j] - U.t[i] != 60 * k:
                    break
                seq.append((k + 1, U.pon[j]))
                E += max(0.0, U.Q[j]) / 60.0
            if len(seq) >= 5 and ql > 0.3:
                U.stops.append({'t': U.t[i], 'ql': ql, 'seq': seq, 'E': E})
    U.first, U.last = U.t[0], U.t[-1]
    return U


def rerate(U, series, DP):
    """A copy of U whose clock driver (b) runs on another Series' rate table (Bronze: the donor's)."""
    import copy
    V = copy.copy(U)
    V.db, V.mb = [], []
    mb = 0.0
    n = len(U.t)
    for i in range(n):
        k = U.kind[i]
        if k in (1, 2):
            d = DP.rate(series, U.air[i], U.rh[i]) / 60.0
            mb += d
        else:
            d = 0.0
            if k == 0:
                mb *= U.melt[i]
        V.db.append(d)
        V.mb.append(mb)
        if k == 3 and (i + 1 == n or U.kind[i + 1] != 3):
            mb = 0.0
    V.eps = [dict(e, mb=V.mb[e['i0'] - 1]) for e in U.eps]
    return V


# --------------------------------------------------------------------------------------------------- parameters
SERIES_P = {   # name: (start, lo, hi)
    'k_ice': (0.5, 0.0, 6.0),
    'G': (1.0, 0.02, 20.0),       # (a) beta: frost capture share; (b) M_ice: kg of frost at ice 1
    'e0': (0.1, 0.0, 1.0),        # kWh: coil warm-up per defrost
    'a_qs': (0.5, 0.0, 8.0), 'tau_qs': (4.0, 1.0, 15.0), 'a_ps': (-0.05, -0.4, 0.4), 'tau_ps': (30.0, 10.0, 120.0),
    'a_qd': (0.8, 0.0, 8.0), 'tau_qd': (3.0, 1.0, 15.0), 'a_pd': (0.0, -0.4, 0.4), 'tau_pd': (15.0, 5.0, 120.0),
    'b_stop': (0.1, 0.0, 1.0), 'tau_stop': (3.0, 1.0, 20.0),
    'dte_trig': (0.0, -8.0, 4.0),  # K on the modelled pipe temperature for the trigger only (free with --free-trigger-offset)
}
NAMES = list(SERIES_P)


class Model:
    """The ADR-5 parameter set: Series params, per-unit hf and ln ff, the normalisation (M_ice or gamma), the measured
    event constants (P_def, duration d0 + d1 m_frost) and the hardware context."""

    def __init__(self, driver):
        self.driver = driver
        self.s = {k: v[0] for k, v in SERIES_P.items()}
        if driver == 'b':
            self.s['G'] = 0.5
        self.hf, self.lff = {}, {}
        self.norm = 1.0            # (a) M_ice kg; (b) gamma
        self.P_def, self.d0, self.d1 = 1.0, 5.0, 0.0

    def ff(self, u):
        return math.exp(self.lff.get(u, 0.0))

    def ice(self, u, ma, mb):
        if self.driver == 'a':
            return self.ff(u) * ma / self.norm
        return self.norm * self.ff(u) * mb

    def mfrost(self, u, ma, mb):
        if self.driver == 'a':
            return self.s['G'] * self.ff(u) * ma
        return self.s['G'] * self.ice(u, ma, mb)

    def recov(self, evk, sev):
        """(heat deficit kW, electricity deviation share) after a start (evk 0) or a defrost (1)."""
        s = self.s
        if evk == 0:
            return s['a_qs'] * math.exp(-sev / s['tau_qs']), s['a_ps'] * math.exp(-sev / s['tau_ps'])
        if evk == 1:
            return s['a_qd'] * math.exp(-sev / s['tau_qd']), s['a_pd'] * math.exp(-sev / s['tau_pd'])
        return 0.0, 0.0

    def dump(self):
        return {'driver': self.driver, 'series': {k: round(v, 5) for k, v in self.s.items()},
                'norm': round(self.norm, 5), 'norm_is': 'frost-mass driver at ice 1 (kg before beta)' if self.driver == 'a' else 'gamma',
                'P_def_kw': round(self.P_def, 4), 'duration_min': [round(self.d0, 3), round(self.d1, 3)],
                'heat_factor': {str(k): round(v, 4) for k, v in self.hf.items()},
                'frost_factor': {str(k): round(math.exp(v), 4) for k, v in self.lff.items()}}


# --------------------------------------------------------------------------------------------------- residual blocks
def rows_res(M, rows):
    out = []
    for r in rows:
        u = r['u']
        x = M.s['k_ice'] * M.ice(u, r['ma'], r['mb'])
        dq, dp = M.recov(r['evk'], r['sev'])
        Pc = r['Pc'] / (1.0 + dp)
        hz = _hzinv(r['g'][0], _at(r['g'], x, 0), Pc)
        if hz is None:
            out.append(0.0)
            continue
        q = _hzval(r['g'][0], _at(r['g'], x, 1), hz) * M.hf.get(u, 1.0) - dq
        out.append((q - r['Q']) / r['sig'])
    return out


def ev_res(M, eps):
    return [(M.s['e0'] + L_FUS * M.mfrost(e['u'], e['ma'], e['mb']) - e['E']) / (0.03 + 0.1 * e['E']) for e in eps]


def stop_res(M, stops):
    out = []
    for st in stops:
        b, tau = M.s['b_stop'], M.s['tau_stop']
        E = sum(b * st['ql'] * math.exp(-k / tau) for k, pon in st['seq'] if pon) / 60.0
        out.append((E - st['E']) / (0.01 + 0.1 * st['E']))
    return out


def sim_interval(M, U, ep, cap_mult=3.0):
    """Running minutes from the previous defrost's end until the modelled trigger fires (or a cap)."""
    RF = _G['RF']
    p, cond = U.p, U.cond
    flat, kfr = p['coil_latent_share'], p.get('frost_latent_loss_share', 0.0)
    k = M.s['k_ice']
    t_obs = ep['clock']
    cap = cap_mult * t_obs + 60
    minh = cond.get('min_heating_min') or 35
    below_n = cond.get('pipe_below_min') or 3
    force = (cond.get('auto_force_after_h') or 0) * 60
    force_t = cond.get('auto_force_below_outdoor_c')
    ma = mb = 0.0
    clock = below = 0
    j = ep['prev_end']
    n = len(U.t)
    lastt = U.t[j] if j < n else 0
    while j < n:
        if U.t[j] - lastt > 3600:
            return None
        lastt = U.t[j]
        kd = U.kind[j]
        if kd in (1, 2):
            ma += U.da[j]
            mb += U.db[j]
            clock += 1
            x = k * M.ice(U.sid, ma, mb)
            te = RF._coil_te(U.air[j], U.rh[j], U.qe[j], U.g0[j] / (1.0 + min(3.0, x)), flat, kfr)
            below = below + 1 if te + M.s['dte_trig'] < U.line[j] else 0
            if clock > minh and below >= below_n:
                return clock
            if force and force_t is not None and clock >= force and U.outu[j] < force_t:
                return clock
            if clock >= cap:
                return cap
        elif kd == 0:
            ma *= U.melt[j]
            mb *= U.melt[j]
        j += 1
    return None


def int_res(M, Us, ivs):
    out = []
    for u, ep in ivs:
        tp = sim_interval(M, Us[u], ep)
        out.append(0.0 if tp is None else math.log((tp + 10.0) / (ep['clock'] + 10.0)) / 0.25)
    return out


# ------------------------------------------------------------------------------------------------- tables (cycles)
def frost_cycle(M, tp, hz, k_series_ff=1.0, detail=False):
    """(Q avg, P avg) over one frost cycle at constant hz (decision 7): from a clean coil, ice growing, the trigger,
    the defrost event, the recovery after it. None if outside the grid."""
    g = tp['g']
    nodes = g[0]
    k = M.s['k_ice']
    da, db = tp['da'], tp['db']
    ma = mb = 0.0
    sq = sp = 0.0
    below = 0
    cond = tp['cond']
    minh, below_n = cond.get('min_heating_min') or 35, cond.get('pipe_below_min') or 3
    force, force_t = (cond.get('auto_force_after_h') or 0) * 60, cond.get('auto_force_below_outdoor_c')
    hf = 1.0
    trig = None
    rq = rp = 0.0                 # the recovery after the cycle's defrost (only when the cycle has one)
    for m in range(1, 361):
        ma += da
        mb += db
        ice = (k_series_ff * ma / M.norm) if M.driver == 'a' else M.norm * k_series_ff * mb
        x = k * ice
        i, f = _xi(x)
        v = []
        for kk in (0, 1, 2):
            v.append(_hzval(nodes, [r[i][kk] * (1 - f) + r[i + 1][kk] * f for r in g[1]], hz))
        dq, dp = M.recov(1, m)
        sq += v[1] * hf
        sp += v[0]
        rq += dq
        rp += v[0] * dp
        below = below + 1 if v[2] + M.s['dte_trig'] < tp['line'] else 0
        if (m > minh and below >= below_n) or (force and force_t is not None and m >= force and tp['out'] < force_t) \
                or (tp.get('clock_min') and m >= tp['clock_min']):    # a clock trigger (baseline study: no rule / blocker check)
            trig = m
            break
    if trig is None:
        # no defrost within 6 h: the clean/iced running without events (no recovery: no defrost happened)
        return sq / 360.0, sp / 360.0, None
    sq -= rq
    sp += rp
    mf = (M.s['G'] * k_series_ff * ma) if M.driver == 'a' else M.s['G'] * ice
    Dd = max(2.0, min(15.0, M.d0 + M.d1 * mf))
    E = M.s['e0'] + L_FUS * mf
    T = trig + Dd
    if detail:
        return (sq - 60.0 * E) / T, (sp + M.P_def * Dd) / T, {'interval_min': trig, 'defrost_min': round(Dd, 2),
                                                               'frost_kg': round(mf, 3), 'E_kwh': round(E, 3)}
    return (sq - 60.0 * E) / T, (sp + M.P_def * Dd) / T, trig


def table_pred(M, tp):
    """Average electricity (kW, + the EN 14511 pump share) at the point's capacity: hz by bisection on the cycle heat."""
    nodes = tp['g'][0]
    lo, hi = nodes[0] * 0.85, nodes[-1] * 1.1
    qlo = frost_cycle(M, tp, lo)[0]
    qhi = frost_cycle(M, tp, hi)[0]
    if not (qlo <= tp['cap'] <= qhi):
        return None
    for _ in range(14):
        mid = 0.5 * (lo + hi)
        if frost_cycle(M, tp, mid)[0] < tp['cap']:
            lo = mid
        else:
            hi = mid
    hz = 0.5 * (lo + hi)
    q, pw, info = frost_cycle(M, tp, hz, detail=True)
    return pw + tp['pump_en'], hz, info


def tab_res(M, tps):
    out = []
    for tp in tps:
        r = table_pred(M, tp)
        out.append(0.0 if r is None else (r[0] - tp['pin']) / tp['pin'] / 0.05)
    return out


# ---------------------------------------------------------------------------------------------------- the fit
def huber_w(r, d=2.0):
    a = abs(r)
    return 1.0 if a <= d else math.sqrt(d / a)


def solve_lin(A, b):
    n = len(b)
    M_ = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(M_[r][c]))
        if abs(M_[piv][c]) < 1e-14:
            return None
        M_[c], M_[piv] = M_[piv], M_[c]
        for r in range(n):
            if r != c:
                f = M_[r][c] / M_[c][c]
                if f:
                    for k in range(c, n + 1):
                        M_[r][k] -= f * M_[c][k]
    return [M_[i][n] / M_[i][i] for i in range(n)]


class Fit:
    """Levenberg-Marquardt over named parameters with blocks of residuals (each a function of the model, with the
    parameter names it depends on), Huber-reweighted, each block scaled to its share."""

    def __init__(self, M, blocks, free, bounds, priors=None, log=print):
        self.M, self.blocks, self.free, self.bounds, self.priors, self.log = M, blocks, free, bounds, priors or {}, log

    def get(self, n):
        M = self.M
        if n.startswith('hf:'):
            return M.hf[int(n[3:])]
        if n.startswith('ff:'):
            return M.lff[int(n[3:])]
        return M.s[n]

    def set(self, n, v):
        M = self.M
        lo, hi = self.bounds[n]
        v = min(hi, max(lo, v))
        if n.startswith('hf:'):
            M.hf[int(n[3:])] = v
        elif n.startswith('ff:'):
            M.lff[int(n[3:])] = v
        else:
            M.s[n] = v

    def eval_blocks(self, only=None, cache=None):
        res = {}
        for name, (fn, deps, share) in self.blocks.items():
            if cache is not None and only is not None and not (deps == '*' or only in deps or
                                                                 (only.startswith(('hf:', 'ff:')) and 'unit' in deps)):
                res[name] = cache[name]
            else:
                res[name] = fn(self.M)
        return res

    def vector(self, res, wts):
        v = []
        for name, r in res.items():
            sc, w = wts[name]
            v += [x * sc * wi for x, wi in zip(r, w)]
        for n, (c, sd) in self.priors.items():
            if n in self.free:
                v.append((self.get(n) - c) / sd)
        return v

    def weights(self, res):
        wts = {}
        for name, r in res.items():
            share = self.blocks[name][2]
            w = [huber_w(x) for x in r]
            n = max(1, sum(1 for x in r if x != 0.0))
            wts[name] = (math.sqrt(share * 1000.0 / n), w)
        return wts

    def run(self, iters=8, lam=1e-2):
        free = self.free
        for it in range(iters):
            t0 = time.time()
            base = self.eval_blocks()
            wts = self.weights(base)
            r0 = self.vector(base, wts)
            c0 = sum(x * x for x in r0)
            J = []
            for n in free:
                v = self.get(n)
                lo, hi = self.bounds[n]
                h = (0.5 if n == 'dte_trig' else 0.1 if n.startswith('ff:') else 0.03 * max(abs(v), 0.05) if n == 'k_ice'
                     else 1e-3 * max(abs(v), 0.05))   # the trigger moves in whole minutes: steps it can see
                if v + h > hi:
                    h = -h
                self.set(n, v + h)
                rr = self.vector(self.eval_blocks(only=n, cache=base), wts)
                self.set(n, v)
                J.append([(a - b) / h for a, b in zip(rr, r0)])
            m = len(free)
            JtJ = [[sum(J[i][k] * J[j][k] for k in range(len(r0))) for j in range(m)] for i in range(m)]
            Jtr = [sum(J[i][k] * r0[k] for k in range(len(r0))) for i in range(m)]
            ok = False
            for _ in range(8):
                A = [[JtJ[i][j] + (lam * (JtJ[i][i] + 1e-9) if i == j else 0.0) for j in range(m)] for i in range(m)]
                d = solve_lin(A, [-x for x in Jtr])
                if d is None:
                    lam *= 10
                    continue
                old = {n: self.get(n) for n in free}
                for n, dv in zip(free, d):
                    self.set(n, old[n] + dv)
                c1 = sum(x * x for x in self.vector(self.eval_blocks(), wts))
                if c1 < c0:
                    lam = max(1e-6, lam / 5)
                    ok = True
                    break
                for n in free:
                    self.set(n, old[n])
                lam *= 8
            self.log(f'  LM it {it}: cost {c0:.1f} -> {c1:.1f} lam {lam:.1e} ({time.time() - t0:.0f} s)' if ok else
                     f'  LM it {it}: no step (cost {c0:.1f})')
            if not ok or (c0 - c1) / max(1e-9, c0) < 1e-4:
                break
        return self.M


# ----------------------------------------------------------------------------------------------- fit data assembly
def normalise(M, eps):
    """(a) M_ice = median frost mass at an observed defrost; (b) gamma = 1 / median clock-ice at one; ln ff mean 0."""
    us = sorted({e['u'] for e in eps})
    if us and len(us) > 1:
        g = S.fmean(M.lff.get(u, 0.0) for u in us)
        for u in us:
            M.lff[u] = M.lff.get(u, 0.0) - g
        if M.driver == 'a':
            M.s['G'] *= math.exp(g)
    if M.driver == 'a':
        v = [M.ff(e['u']) * e['ma'] for e in eps if e['ma'] > 0]
        if v:
            M.norm = max(1e-4, S.median(v))
    else:
        v = [M.ff(e['u']) * e['mb'] for e in eps if e['mb'] > 0]
        if v:
            M.norm = 1.0 / max(1e-4, S.median(v))


def pick_rows(U, lo, hi, n, rnd):
    cand = []
    for i in range(1, len(U.t)):
        if not lo <= U.t[i] < hi or U.kind[i] != 1 or U.heat_[i] or U.dhwn[i]:
            continue
        Q, P, fT, rT = U.Q[i], U.P[i], U.fT[i], U.rT[i]
        if fT is None or rT is None or Q < 0.3 or P < 0.25 or fT - rT < 0.5 or U.sev[i] < 1:
            continue
        cand.append(i)
    near = [i for i in cand if U.sev[i] < 60]
    far = [i for i in cand if U.sev[i] >= 60]
    k1 = min(len(near), int(0.4 * n))
    sel = rnd.sample(near, k1) + rnd.sample(far, min(len(far), n - k1))
    return sel, len(cand)


def row_jobs(U, sel, key0):
    RF = _G['RF']
    jobs, meta = [], []
    for i in sel:
        jobs.append(((key0, i), U.p, U.rT[i], U.lpm[i], U.air[i], U.rh[i], None, 'P', U.P[i],
                     (0.8, 0.9, 1.0, 1.1, 1.25)))
        meta.append(i)
    return jobs


def make_rows(U, sel, grids):
    RF, MH = _G['RF'], _G['MH']
    rows = []
    for i in sel:
        g = grids.get((U.sid, i))
        if g is None:
            continue
        rows.append({'u': U.sid, 'Q': U.Q[i], 'Pc': U.P[i] - OP.pump_kw(U.lpm[i]),
                     'sig': RF.q_sigma({'lpm': U.lpm[i], 'flow': U.fT[i], 'inlet': U.rT[i], 'q': U.Q[i]}, True),
                     'ma': U.ma[i], 'mb': U.mb[i], 'evk': U.evk[i], 'sev': U.sev[i], 'g': g, 'air': U.air[i]})
    return rows


def ep_set(U, lo, hi):
    return [dict(e, u=U.sid) for e in U.eps if lo <= e['t'] < hi and not e['heater'] and e['D'] >= 2]


def iv_set(U, lo, hi, nmax, rnd):
    v = [(U.sid, e) for e in U.eps if lo <= e['t'] < hi and e['prev_end'] is not None and e['clock'] >= 10
         and U.t[e['i0']] - U.t[e['prev_end']] < 86400]
    return rnd.sample(v, min(len(v), nmax))


def stop_set(U, lo, hi, nmax, rnd):
    v = [s for s in U.stops if lo <= s['t'] < hi]
    return rnd.sample(v, min(len(v), nmax))


# ------------------------------------------------------------------------------------------------------ table points
def table_jobs(models, cache, p_of, key0):
    from .. import tables as TB
    pts = TB.panasonic_points(models)
    try:
        pts += TB.keymark_points(models, cache)
    except Exception as e:
        print(f'keymark: not available ({e})', flush=True)
    return pts


def table_prep(pts, p_of, cond_of, rate_series, DP, MH, grids_fn, key0):
    """Grids per table point (nodes around the clean hz for the capacity) and its frost increments."""
    from ..cycle_fit import DP_INT_KPA, Q_NOM, PUMP_ETA
    RF = _G['RF']
    jobs = []
    for k, pt in enumerate(pts):
        p = p_of(pt['hw'])
        jobs.append(((key0, k), p, pt['ret'], pt['lpm'], pt['out'], pt.get('rh', 85.0), pt.get('fan'), 'Q', pt['cap'],
                     (0.9, 1.0, 1.12, 1.28, 1.5, 1.8)))
    grids = grids_fn(jobs)
    out = []
    for k, pt in enumerate(pts):
        g = grids.get((key0, k))
        p = p_of(pt['hw'])
        if g is None:
            out.append(None)
            continue
        cond = cond_of(pt['hw'])
        rh = pt.get('rh', 85.0)
        hz0 = g[2]
        P0, Q0, te0 = (_hzval(g[0], _at(g, 0.0, kk), hz0) for kk in (0, 1, 2))
        fan = pt.get('fan') or RF.fan_of(hz0, pt['out'])
        g0 = RF.coil_g(p, fan, pt['out'])
        da = 0.0
        ts_ = te0 + 1.0
        if ts_ < 0:
            wa, ws = wv(pt['out'], rh), wv(ts_, 100.0)
            if wa > ws:
                vdot = p.get('coil_airflow_520rpm_m3_per_s', RF.AIR_520) * max(0.2, fan / 520.0)
                rho = 1.2754 * 273.15 / (pt['out'] + 273.15)
                da = min(1.0, g0 / (vdot * rho * 1.006)) * vdot * rho * (wa - ws) * 60.0
        line = core.load_module('hardware_config').deice_line(cond, pt['out']) if cond.get('pipe_line_c') else -99.0
        out.append({**pt, 'g': g, 'cond': cond, 'line': line - p.get('outside_pipe_sensor_offset_k', 0.0), 'da': da,
                    'db': DP.rate(rate_series, pt['out'], rh) / 60.0,
                    'pump_en': DP_INT_KPA * (pt['lpm'] / Q_NOM) ** 1.85 * pt['lpm'] / 60000.0 / PUMP_ETA})
    return out


# ------------------------------------------------------------------------------------------------------- windows
def windows_all(U, lo, hi):
    """Heating hours with starts and stops allowed: all 60 minutes present, no hot water / cooling / heater in the hour
    or 10 min before, compressor (or defrost) on >= 10 min, net heat >= 0.3 kWh."""
    out = []
    t0 = int(lo) - int(lo) % 3600 + 3600
    for w in range(t0, int(hi) - 3600 + 1, 3600):
        i0 = U.idx.get(w)
        if i0 is None or i0 + 59 >= len(U.t) or U.t[i0 + 59] != w + 3540:
            continue
        ok = True
        for j in range(max(0, i0 - 10), i0 + 60):
            if U.kind[j] in (2, 4) or U.heat_[j] or U.dhwn[j]:
                ok = False
                break
        if not ok:
            continue
        on = sum(1 for j in range(i0, i0 + 60) if U.kind[j] in (1, 3))
        q = sum(U.Q[j] for j in range(i0, i0 + 60)) / 60.0
        if on < 10 or q < 0.3:
            continue
        out.append(i0)
    return out


def window_obj(U, i0, kind):
    MH = _G['MH']
    mins = range(i0, i0 + 60)
    q = sum(U.Q[j] for j in mins) / 60.0
    pel = sum(U.P[j] for j in mins) / 60.0
    pos = [j for j in mins if U.Q[j] > 0.3 and U.fT[j] is not None and U.kind[j] == 1]
    if len(pos) < 8:
        return None
    fT = S.fmean(U.fT[j] for j in pos)
    lpm = S.fmean(U.lpm[j] for j in pos)
    run = [j for j in mins if U.kind[j] == 1]
    dmin = [j for j in mins if U.kind[j] == 3]
    off = [j for j in mins if U.kind[j] == 0]
    f_on = (len(run) + len(dmin)) / 60.0
    q_run = q / max(0.1, f_on)
    ret = fT - max(0.0, q_run) / (4.18 / 60 * max(1.0, lpm))
    eps = sorted({k for k, e in enumerate(U.eps) if e['i0'] < i0 + 60 and e['i1'] > i0})
    return {'u': U.sid, 'ts': U.t[i0], 'i0': i0, 'kind': kind, 'q': q, 'pel': pel, 'flowT': fT, 'lpm': lpm, 'ret': ret,
            'air': S.fmean(U.air[j] for j in mins), 'rh': S.fmean(U.rh[j] for j in mins), 'q_run': q_run, 'f_on': f_on,
            'run': run, 'dmin': dmin, 'off': [(j, U.pon[j]) for j in off], 'eps': eps, 'ndef': len(eps),
            'pump': OP.pump_kw(lpm)}


def adr_window(M, U, w, mode):
    """ADR-5 prediction for an hour: mode 'P' -> electricity given the net heat; 'Q' -> net heat given electricity."""
    g = w['g']
    nodes = g[0]
    hf = M.hf.get(U.sid, 1.0)
    Wq = [0.0] * 5
    Wp = [0.0] * 5
    dq_sum = 0.0
    for j in w['run']:
        x = M.s['k_ice'] * M.ice(U.sid, U.ma[j], U.mb[j])
        i, f = _xi(x)
        dq, dp = M.recov(U.evk[j], U.sev[j])
        Wq[i] += 1 - f
        Wq[i + 1] += f
        Wp[i] += (1 - f) * (1 + dp)
        Wp[i + 1] += f * (1 + dp)
        dq_sum += dq
    E = 0.0
    for k in w['eps']:
        e = U.eps[k]
        m = M.mfrost(U.sid, e['ma'], e['mb'])
        ov = sum(1 for j in range(e['i0'], e['i1']) if w['i0'] <= j < w['i0'] + 60)
        E += (M.s['e0'] + L_FUS * m) * ov / max(1, e['i1'] - e['i0'])
    MH, RF = _G['MH'], _G['RF']
    stop_heat = 0.0
    for st in U.stops:
        if w['ts'] - 900 <= st['t'] < w['ts'] + 3600:
            for k, pon in st['seq']:
                if pon and w['ts'] <= st['t'] + 60 * (k - 1) < w['ts'] + 3600:
                    stop_heat += M.s['b_stop'] * w['q_run'] * math.exp(-k / M.s['tau_stop']) / 60.0
    P_off = sum(RF.STANDBY_KW + (w['pump'] if pon else 0.0) for _, pon in w['off']) / 60.0
    nn = len(nodes)
    Pn = [sum(Wp[i] * g[1][h][i][0] for i in range(5)) for h in range(nn)]
    Qn = [sum(Wq[i] * g[1][h][i][1] for i in range(5)) for h in range(nn)]
    nrun = len(w['run'])
    qnet = [(Qn[h] * hf - dq_sum) / 60.0 - E + stop_heat for h in range(nn)]
    pnet = [(Pn[h] + nrun * w['pump'] + len(w['dmin']) * M.P_def) / 60.0 + P_off for h in range(nn)]
    if mode == 'P':
        hz = _hzinv(nodes, qnet, w['q'])
        return None if hz is None else _hzval(nodes, pnet, hz)
    hz = _hzinv(nodes, pnet, w['pel'])
    return None if hz is None else _hzval(nodes, qnet, hz)


def a_window(w, kA, L, rate_series, DP, hp_kwh, mode, defrost=True):
    """Baseline A (DFQ): kA x clean cycle at the window's running heat (+ pump) x running share + defrost_plan."""
    g = w['g']
    nodes = g[0]
    RF = _G['RF']
    f = w['f_on']
    dk = DP.rate(rate_series, w['air'], w['rh']) * L * hp_kwh * f if defrost else 0.0
    P_off = sum(RF.STANDBY_KW + (w['pump'] if pon else 0.0) for _, pon in w['off']) / 60.0
    P0 = [r[0][0] for r in g[1]]
    Q0 = [r[0][1] for r in g[1]]
    pn = [kA * (P0[h] + w['pump']) * f + dk + P_off for h in range(len(nodes))]
    qn = [Q0[h] * f for h in range(len(nodes))]
    if mode == 'P':
        hz = _hzinv(nodes, qn, w['q'])
        return None if hz is None else _hzval(nodes, pn, hz)
    hz = _hzinv(nodes, pn, w['pel'])
    return None if hz is None else _hzval(nodes, qn, hz)


CELLS = (('all', lambda r: True), ('air<5', lambda r: r['air'] < 5), ('-2..2', lambda r: -2 <= r['air'] < 2),
         ('air>=5', lambda r: r['air'] >= 5), ('with_defrost', lambda r: r['ndef'] > 0))


def cells(ws, preds, key):
    out = {}
    for name, f in CELLS:
        rr = [(w, p) for w, p in zip(ws, preds) if f(w) and p is not None]
        if len(rr) < 5:
            out[name] = {'n': len(rr)}
            continue
        e = [100 * (p - w[key]) / w[key] for w, p in rr if abs(w[key]) > 1e-6]
        m, pp = sum(w[key] for w, _ in rr), sum(p for _, p in rr)
        out[name] = {'n': len(rr), 'mape': round(S.fmean(abs(x) for x in e), 2),
                     'bias_energy_pct': round(100 * (pp - m) / m, 2)}
    return out


# ------------------------------------------------------------------------------------------------ the A baseline
def a_factors(U, lo, hi, p, rate_series, DP, pool, nmax, rnd):
    """kA (measured / clean model electricity on the steady rows) and the defrost level L, on [lo, hi)."""
    lev = DP.DefrostLevel(rate_series)
    for i in range(len(U.t)):
        if lo <= U.t[i] < hi and U.kind[i] == 1:
            lev.run_minutes(1.0, U.air[i], U.rh[i])
    for e in U.eps:
        if lo <= e['t'] < hi:
            lev.defrost()
    paths = oem.fetch(U.sid, _G['cache'], interval=60, offline=True)
    st = [r for r in oem.steady_rows(paths, 4.18 / 60, interval=60) if lo <= r['ts'] < hi and not r.get('dhw')]
    if len(st) > nmax:
        st = rnd.sample(st, nmax)
    cyc = pool.map(_apower, [(r['q'], r['flowT'], r['lpm'], r['wxT'], r['rh'], p) for r in st], chunksize=10)
    pr = [(r['pel'], c) for r, c in zip(st, cyc) if c]
    kA = sum(a for a, _ in pr) / sum(c for _, c in pr) if pr else 1.0
    return {'kA': kA, 'L': lev.level, 'n_steady': len(pr), 'counted': lev.counted, 'expected': round(lev.expected, 1)}


# ----------------------------------------------------------------------------------------------------- main study
def interval_report(M, Us, ivs, rate_series, DP, levels):
    """Predicted (ADR trigger) vs observed running minutes between defrosts, per unit and air / RH band; with today's
    defrost_plan expectation 60 / (rate x L) as a reference."""
    by = {}
    for u, ep in ivs:
        tp = sim_interval(M, Us[u], ep)
        if tp is None:
            continue
        r_dp = DP.rate(rate_series, ep['air'], ep['rh']) * levels.get(u, 1.0)
        t_dp = 60.0 / r_dp if r_dp > 0 else None
        ab = '<-2' if ep['air'] < -2 else '-2..2' if ep['air'] < 2 else '2..5' if ep['air'] < 5 else '>=5'
        rb = '<80' if ep['rh'] < 80 else '80-90' if ep['rh'] < 90 else '>=90'
        for key in (f'{u}', f'{u}|{ab}', f'all|{ab}', f'all|{ab}|{rb}', 'all'):
            by.setdefault(key, []).append((tp, ep['clock'], t_dp))
    out = {}
    for k, v in sorted(by.items()):
        if len(v) < 5:
            continue
        lr = [math.log((a + 10) / (b + 10)) for a, b, _ in v]
        ld = [math.log((min(600, c) + 10) / (b + 10)) for _, b, c in v if c]
        out[k] = {'n': len(v), 'obs_median_min': round(S.median(b for _, b, _ in v), 1),
                  'pred_median_min': round(S.median(a for a, _, _ in v), 1),
                  'median_ratio': round(math.exp(S.median(lr)), 3), 'mean_abs_log': round(S.fmean(abs(x) for x in lr), 3),
                  'censored_share': round(sum(1 for a, b, _ in v if a >= 3 * b + 60) / len(v), 3),
                  'defrost_plan_median_ratio': round(math.exp(S.median(ld)), 3) if ld else None,
                  'defrost_plan_mean_abs_log': round(S.fmean(abs(x) for x in ld), 3) if ld else None}
    return out


def at_bounds(M, fit):
    out = []
    for n in fit.free:
        lo, hi = fit.bounds[n]
        v = fit.get(n)
        if abs(v - lo) < 1e-6 * max(1, abs(lo)) or abs(v - hi) < 1e-6 * max(1, abs(hi)):
            out.append(f'{n}={v:.4g} [{lo}, {hi}]')
    return out


def build_fit(M, Us, rows, eps, stops, ivs, tps, shares, free_units, series_free, log, iters):
    blocks = {
        'rows': (lambda M_: rows_res(M_, rows), '*', shares['rows']),
        'events': (lambda M_: ev_res(M_, eps), ('G', 'e0', 'unit'), shares['events']),
        'stops': (lambda M_: stop_res(M_, stops), ('b_stop', 'tau_stop'), shares['stops']),
    }
    if ivs and shares.get('intervals'):
        blocks['intervals'] = (lambda M_: int_res(M_, Us, ivs), ('k_ice', 'dte_trig', 'unit'), shares['intervals'])
    if tps and shares.get('tables'):
        blocks['tables'] = (lambda M_: tab_res(M_, tps), tuple(NAMES), shares['tables'])
    bounds = {k: (v[1], v[2]) for k, v in SERIES_P.items()}
    if M.driver == 'b':
        bounds['G'] = (0.01, 30.0)
    free = list(series_free)
    priors = {}
    for u in free_units:
        M.hf.setdefault(u, 1.0)
        M.lff.setdefault(u, 0.0)
        bounds[f'hf:{u}'] = (0.6, 1.4)
        bounds[f'ff:{u}'] = (-2.5, 2.5)
        free += [f'hf:{u}', f'ff:{u}']
        priors[f'ff:{u}'] = (0.0, 0.7)
        priors[f'hf:{u}'] = (1.0, 0.15)
    return Fit(M, blocks, free, bounds, priors, log)


def fit_series(M, Us, data, tps, a, log, series_free=None, free_units=None, outer=None):
    rows, eps, stops, ivs = data
    shares = {'rows': a.share_live * 0.78, 'events': a.share_live * 0.15, 'stops': a.share_live * 0.07,
              'tables': a.share_tables if tps else 0.0, 'intervals': a.share_interval}
    sfree = list(series_free if series_free is not None else [n for n in NAMES if n != 'dte_trig' or a.free_trigger_offset])
    if not stops:
        sfree = [n for n in sfree if n not in ('b_stop', 'tau_stop')]
    fu = sorted(free_units if free_units is not None else {r['u'] for r in rows})
    normalise(M, eps)
    for o in range(outer or a.outer_fit):
        f = build_fit(M, Us, rows, eps, stops, ivs, tps, shares, fu, sfree, log, a.iters)
        if 'dte_trig' in sfree:
            base = f.eval_blocks()
            wts = f.weights(base)
            best = None
            for k in range(-16, 9):
                M.s['dte_trig'] = 0.5 * k
                c = sum(x * x for x in f.vector(f.eval_blocks(only='dte_trig', cache=base), wts))
                if best is None or c < best[0]:
                    best = (c, 0.5 * k)
            M.s['dte_trig'] = best[1]
            log(f'  dte_trig scan: {best[1]} K (cost {best[0]:.1f})')
        f.run(iters=a.iters)
        normalise(M, eps)
        log(f' outer {o}: ' + json.dumps(M.dump()['series']))
    return f


def local_factors(M, Us, U, lo, hi, a, pool_grids, rnd, log):
    """The per-unit heat and frost factors as the integration would learn them locally (Series fixed) on [lo, hi)."""
    sel, _ = pick_rows(U, lo, hi, a.local_rows, rnd)
    grids = pool_grids(row_jobs(U, sel, U.sid))
    rows = make_rows(U, sel, grids)
    eps = ep_set(U, lo, hi)
    ivs = iv_set(U, lo, hi, a.max_intervals, rnd)
    M.hf[U.sid] = 1.0
    M.lff[U.sid] = 0.0
    shares = {'rows': a.share_live * 0.78, 'events': a.share_live * 0.15, 'stops': 0.0, 'tables': 0.0,
              'intervals': a.share_interval}
    keep = M.norm
    f = build_fit(M, Us, rows, eps, [], ivs, [], shares, [U.sid], [], log, a.iters)
    f.run(iters=a.iters)
    M.norm = keep
    return {'rows': len(rows), 'defrosts': len(eps), 'intervals': len(ivs), 'hf': round(M.hf[U.sid], 4),
            'ff': round(M.ff(U.sid), 4)}


def score_windows(M, Us, W, Afac, rate_series, DP, hp, extra=None):
    """Per window class: ADR, A, A0 (and extra variants) electricity / heat cells, per unit group."""
    out = {}
    for cls in ('running', 'all_hours'):
        for grp, sel in (('fitted_units', lambda w: w['u'] not in _G['holdout']), ('holdout_unit', lambda w: w['u'] in _G['holdout']),
                         ('all_units', lambda w: True)):
            ws = [w for w in W if w['kind'] == cls and sel(w)]
            if not ws:
                continue
            res = {'n': len(ws)}
            variants = {'ADR5': lambda w, m: adr_window(M, Us[w['u']], w, m),
                        'A': lambda w, m: a_window(dict(w, g=w.get('g_ship', w['g'])), Afac[w['u']]['kA'], Afac[w['u']]['L'], rate_series, DP, hp, m),
                        'A0_no_defrost_term': lambda w, m: a_window(dict(w, g=w.get('g_ship', w['g'])), Afac[w['u']]['kA'], 1.0, rate_series, DP, hp, m, False)}
            variants.update(extra or {})
            for v, fn in variants.items():
                pe = [fn(w, 'P') for w in ws]
                qe = [fn(w, 'Q') for w in ws]
                res[v] = {'elec': cells(ws, pe, 'pel'), 'heat': cells(ws, qe, 'q')}
            out[f'{cls}|{grp}'] = res
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--units', required=True)
    ap.add_argument('--name', required=True)
    ap.add_argument('--cache', default=os.path.join(os.path.dirname(os.path.dirname(__file__)), 'cache'))
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--driver', default='a', choices=('a', 'b'))
    ap.add_argument('--test-from', default='2026-10-01')
    ap.add_argument('--train-from', default='2025-10-01')
    ap.add_argument('--holdout-unit', type=int, default=731)
    ap.add_argument('--rows', type=int, default=800, help='fit rows per unit')
    ap.add_argument('--local-rows', type=int, default=400)
    ap.add_argument('--max-intervals', type=int, default=250)
    ap.add_argument('--max-stops', type=int, default=300)
    ap.add_argument('--max-windows', type=int, default=700, help='test windows per unit and class')
    ap.add_argument('--steady-rows', type=int, default=1200, help='A: steady rows per unit for kA')
    ap.add_argument('--iters', type=int, default=6)
    ap.add_argument('--outer-fit', type=int, default=2)
    ap.add_argument('--share-live', type=float, default=0.7)
    ap.add_argument('--share-tables', type=float, default=0.3)
    ap.add_argument('--share-interval', type=float, default=0.2)
    ap.add_argument('--no-tables', action='store_true')
    ap.add_argument('--free-trigger-offset', action='store_true', help='fit a Series offset (K) on the modelled pipe '
                    'temperature the trigger sees (dte_trig)')
    ap.add_argument('--bronze', action='store_true')
    ap.add_argument('--donor', default='L')
    ap.add_argument('--donor-units', default='644,648,405')
    ap.add_argument('--local-windows', default='2026-04-10:2026-05-01,2026-01-05:2026-01-26')
    ap.add_argument('--tf-iters', type=int, default=20)
    ap.add_argument('--bronze-iters', type=int, default=6)
    a, _ = ap.parse_known_args(argv)
    t_start = time.time()
    oem.STABLE_K, oem.NO_HEATER, oem.IDLE_HEAT, oem.BACKUP_HEATER = 1.0, True, True, True
    RF = core.load()[0]
    HC = core.load_module('hardware_config')
    MH = core.load_module('measured_history')
    DP = core.load_module('defrost_plan')
    fm = HC.FittedModel()
    _, spec = fm.for_model('MDC07J3E5')
    p_ship = {**RF.defaults(), **spec['params'], '_newton': bool(spec.get('newton', True))}
    _G.update(RF=RF, MH=MH, HY=MH, pump=OP.pump_kw, cache=a.cache, holdout={a.holdout_unit})
    rnd = random.Random(0)
    cut, tr0 = _ts(a.test_from), _ts(a.train_from)
    series_models = {'J': ['MDC05J3E5', 'MDC07J3E5', 'MDC09J3E5']}
    cond_of = lambda hw: HC.deice_condition(HC.resolve(HC.load_models()[hw], HC.load_series()[RF.SERIES_OF.get(hw, hw)]))
    log = lambda m: print(m, flush=True)
    doc = {'what': 'ADR-0005 prototype (J): three-part formulation, ice driver ' + a.driver + (' + J as Bronze' if a.bronze else ''),
           'fitted_model': fm.header, 'source': oem.ATTRIBUTION, 'args': vars(a)}
    units = [int(x) for x in a.units.split(',') if x]
    pool = Pool(a.workers)
    _G['p'] = p_ship

    def pool_grids(jobs):
        res = pool.map(_grid_task, jobs, chunksize=4)
        return {k: g for k, g in res if g is not None}

    def p_for(hw, base):
        return RF.for_hw(base, hw)

    # ---------------- J units: data, A baseline factors
    Us, raw = {}, {}
    for u in units:
        t0 = time.time()
        p_u = {**p_for(UNIT_MODEL[u], p_ship), '_newton': p_ship['_newton']}
        U = prep_unit(u, a, p_u, cond_of(UNIT_MODEL[u]), 'J', DP, MH, RF)
        Us[u] = U
        log(f'unit {u}: {len(U.t)} minutes, {len(U.eps)} defrosts, {len(U.stops)} stops ({time.time() - t0:.0f} s)')
    Afac = {}
    for u in units:
        Afac[u] = a_factors(Us[u], tr0, cut, Us[u].p, 'J', DP, pool, a.steady_rows, rnd)
        log(f'A factors {u}: {Afac[u]}')
    doc['A_factors'] = {str(u): {k: round(v, 4) if isinstance(v, float) else v for k, v in f.items()} for u, f in Afac.items()}
    doc['data'] = {str(u): {'first': _day(U.first), 'last': _day(U.last), 'minutes': len(U.t),
                            'defrosts_train': sum(1 for e in U.eps if tr0 <= e['t'] < cut),
                            'defrosts_test': sum(1 for e in U.eps if e['t'] >= cut)} for u, U in Us.items()}

    # ---------------- test windows (the same for every variant)
    W = []
    wjobs = []
    for u in units:
        U = Us[u]
        # DFQ running windows: rebuilt from the minute columns (compressor on throughout and 30 min before)
        allw = windows_all(U, cut, U.last + 60)
        runw = [i0 for i0 in allw if all(U.kind[j] in (1, 3) for j in range(i0, i0 + 60))
                and i0 >= 30 and all(U.kind[j] in (1, 3) for j in range(i0 - 30, i0)) and U.t[i0] - U.t[i0 - 30] == 1800]
        for cls, lst in (('running', runw), ('all_hours', allw)):
            lst = rnd.sample(lst, min(len(lst), a.max_windows))
            for i0 in lst:
                w = window_obj(U, i0, cls)
                if w is None:
                    continue
                W.append(w)
                wjobs.append(((u, cls, i0), U.p, w['ret'], w['lpm'], w['air'], w['rh'], None, 'Q', max(0.3, w['q_run']),
                              (0.5, 0.65, 0.8, 0.9, 1.0, 1.12, 1.3, 1.55)))
    t0 = time.time()
    wg = pool_grids(wjobs)
    for w in W:
        w['g'] = wg.get((w['u'], w['kind'], w['i0']))
    W = [w for w in W if w['g'] is not None]
    log(f'test windows: {len(W)} with grids ({time.time() - t0:.0f} s)')

    # ---------------- table points of J
    from .. import tables as TB
    from ..start_values import _split
    tpts = []
    if not a.no_tables:
        tpts = table_jobs(series_models['J'], a.cache, None, 'T')
    split = {}
    for src in sorted({x['src'] for x in tpts}):
        f_, h_ = _split([x for x in tpts if x['src'] == src], 3)
        for x in f_:
            x['held'] = False
        for x in h_:
            x['held'] = True
    doc['table_points'] = {'n': len(tpts), 'held_out': sum(1 for x in tpts if x.get('held')),
                           'sources': sorted({x['src'] for x in tpts})}

    def tables_for(M, base_p, key):
        tps = table_prep(tpts, lambda hw: {**p_for(hw, base_p), '_newton': True}, cond_of, 'J', DP, MH, pool_grids, key)
        return tps

    def table_report(M, tps, base_p, label):
        """Held-out table points: ADR frost-cycle average vs today's (shipped steady + defrost_plan; steady alone)."""
        rows = []
        for pt, tp in zip(tpts, tps):
            if not pt.get('held'):
                continue
            r = table_pred(M, tp) if tp is not None else None
            e_adr = None if r is None else 100 * (r[0] - pt['pin']) / pt['pin']
            e_today = TB.residual_pct(RF, base_p, pt)
            e_steady = TB.residual_pct(RF, base_p, dict(pt, defrost_kw=0.0))
            rows.append({'model': pt['model'], 'src': pt['src'], 'out': pt['out'], 'water': pt['water'], 'rh': pt.get('rh'),
                         'adr_pct': None if e_adr is None else round(e_adr, 2), 'today_plan_pct': None if e_today is None else round(e_today, 2),
                         'today_steady_pct': None if e_steady is None else round(e_steady, 2),
                         'cycle': r[2] if r else None})
        summ = {}
        for band, f in (('all', lambda x: True), ('<=-10', lambda x: x['out'] <= -10), ('-7..2', lambda x: -8 <= x['out'] <= 2),
                        ('A2', lambda x: x['out'] == 2), ('A-7', lambda x: x['out'] == -7), ('>2', lambda x: x['out'] > 2)):
            rr = [x for x in rows if f(x) and x['adr_pct'] is not None and x['today_plan_pct'] is not None]
            if rr:
                summ[band] = {'n': len(rr), **{k + '_mape': round(S.fmean(abs(x[k]) for x in rr), 2) for k in ('adr_pct', 'today_plan_pct', 'today_steady_pct') if all(x[k] is not None for x in rr)},
                              **{k + '_bias': round(S.fmean(x[k] for x in rr), 2) for k in ('adr_pct', 'today_plan_pct', 'today_steady_pct') if all(x[k] is not None for x in rr)}}
        # every A2 / A-7 point (fitted and held out): does the frost-cycle average reproduce the rating?
        a2 = []
        for pt, tp in zip(tpts, tps):
            if pt['out'] in (2.0, -7.0) and tp is not None:
                r = table_pred(M, tp)
                if r:
                    a2.append({'model': pt['model'], 'src': pt['src'], 'out': pt['out'], 'water': pt['water'],
                               'adr_pct': round(100 * (r[0] - pt['pin']) / pt['pin'], 2),
                               'today_plan_pct': (lambda e: None if e is None else round(e, 2))(TB.residual_pct(RF, base_p, pt)),
                               'today_steady_pct': (lambda e: None if e is None else round(e, 2))(TB.residual_pct(RF, base_p, dict(pt, defrost_kw=0.0))),
                               'cycle': r[2]})
        return {'label': label, 'held_out_summary': summ, 'held_out': rows, 'A2_A-7_all': a2,
                'unsolved_held_out': sum(1 for x in rows if x['adr_pct'] is None)}

    lo_hi = lambda u: (tr0, cut)
    fit_units = [u for u in units if u != a.holdout_unit]

    def silver(driver, base_p, tag):
        M = Model(driver)
        t0 = time.time()
        rows, eps, stops, ivs = [], [], [], []
        for u in fit_units:
            U = Us[u]
            sel, ncand = pick_rows(U, tr0, cut, a.rows, rnd)
            g = pool_grids(row_jobs(U, sel, u))
            rows += make_rows(U, sel, g)
            eps += ep_set(U, tr0, cut)
            stops += stop_set(U, tr0, cut, a.max_stops, rnd)
            ivs += iv_set(U, tr0, cut, a.max_intervals, rnd)
        M.P_def = S.median(e['Pm'] for e in eps) if eps else 1.0
        log(f'{tag}: rows {len(rows)}, defrosts {len(eps)}, stops {len(stops)}, intervals {len(ivs)} ({time.time() - t0:.0f} s)')
        tps_all = tables_for(M, base_p, tag) if tpts else []
        # points at or below -10 C are left out of the ADR parameters' fit: there the tables sit below the steady
        # cycle (its extrapolation, not defrosts) and would pull the defrost terms the wrong way
        tps = [x for x in tps_all if x is not None and not x.get('held') and x['out'] > -10]
        fit = fit_series(M, Us, (rows, eps, stops, ivs), tps, a, log)
        # the event duration from the observed defrosts (for the table cycles and the plan): D = d0 + d1 m_frost
        xs = [(M.mfrost(e['u'], e['ma'], e['mb']), e['D']) for e in eps]
        if len(xs) > 10:
            mx, my = S.fmean(x for x, _ in xs), S.fmean(y for _, y in xs)
            vx = sum((x - mx) ** 2 for x, _ in xs)
            M.d1 = sum((x - mx) * (y - my) for x, y in xs) / vx if vx > 0 else 0.0
            M.d0 = my - M.d1 * mx
        res = {'params': M.dump(), 'at_bounds': at_bounds(M, fit), 'n': {'rows': len(rows), 'defrosts': len(eps),
               'stops': len(stops), 'intervals': len(ivs), 'table_points_fitted': len(tps)},
               'train_residual_rms': {k: round(math.sqrt(S.fmean(x * x for x in v)), 3) for k, v in fit.eval_blocks().items() if v}}
        # held-out unit: its local factors on its own train data (Series fixed), as the integration would
        res['holdout_local'] = local_factors(M, Us, Us[a.holdout_unit], tr0, cut, a, pool_grids, rnd, log)
        return M, res, tps_all

    out = {}
    if not a.bronze:
        M, res, tps_all = silver(a.driver, p_ship, 'silver')
        res['scores'] = score_windows(M, Us, W, Afac, 'J', DP, DP.HP_KWH['J'])
        ivs_test = []
        for u in units:
            ivs_test += iv_set(Us[u], cut, Us[u].last + 60, 400, rnd)
        res['intervals_test'] = interval_report(M, Us, ivs_test, 'J', DP, {u: f['L'] for u, f in Afac.items()})
        res['intervals_train'] = interval_report(M, Us, [x for u in fit_units for x in iv_set(Us[u], tr0, cut, 200, rnd)], 'J', DP,
                                                 {u: f['L'] for u, f in Afac.items()})
        if tps_all:
            res['tables'] = table_report(M, tps_all, p_ship, 'shipped J clean coil')
        # Silver with only 3 weeks of local data per unit (the Bronze comparison's local factors)
        res['local_3w'] = {}
        for win in a.local_windows.split(','):
            lo_, hi_ = (_ts(x) for x in win.split(':'))
            import copy
            M2 = copy.deepcopy(M)
            lf = {u: local_factors(M2, Us, Us[u], lo_, hi_, a, pool_grids, rnd, log) for u in units}
            res['local_3w'][win] = {'factors': lf, 'scores': score_windows(M2, Us, W, Afac, 'J', DP, DP.HP_KWH['J'])}
        out['silver'] = res
    else:
        out['bronze'] = bronze(a, Us, W, Afac, tpts, units, p_ship, RF, HC, MH, DP, pool, pool_grids, rnd, log, cond_of,
                               tables_for, table_report, tr0, cut)
    doc['results'] = out
    doc['runtime_s'] = round(time.time() - t_start)
    pool.close()
    os.makedirs('models', exist_ok=True)
    with open(os.path.join('models', a.name + '.json'), 'w') as f:
        json.dump(doc, f, indent=1, default=str)
    md = summary_md(doc)
    with open(os.path.join('models', a.name + '_units.md'), 'w') as f:
        f.write(md)
    print(md)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            f.write(md)


# ------------------------------------------------------------------------------------------------ J as Bronze
def bronze(a, Us, W, Afac, tpts, units, p_ship, RF, HC, MH, DP, pool, pool_grids, rnd, log, cond_of, tables_for,
           table_report, tr0, cut):
    import copy
    res = {'donor': a.donor, 'donor_units': a.donor_units}
    # 1. the donor: its clean coil from the leave-J-out joint fit (start_noJ.json: T-CAP J + L + L9 units, never J
    #    data), its ADR-5 parts fitted on its own public live units
    with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'start_noJ.json')) as f:
        p_noJ = RF.from_legacy(json.load(f)['params'])
    p_noJ = {**RF.defaults(), **p_noJ, '_newton': True}
    dunits = [int(x) for x in a.donor_units.split(',') if x]
    DUs = {}
    for u in dunits:
        try:
            pu = {**RF.for_hw(p_noJ, UNIT_MODEL[u]), '_newton': True}
            U = prep_unit(u, a, pu, cond_of(UNIT_MODEL[u]), a.donor, DP, MH, RF)
        except Exception as e:
            log(f'donor unit {u}: {e!r}')
            continue
        DUs[u] = U
        log(f'donor unit {u}: {len(U.t)} minutes, {len(U.eps)} defrosts')
    Md = Model(a.driver)
    rows, eps, stops, ivs = [], [], [], []
    for u, U in DUs.items():
        sel, _ = pick_rows(U, tr0, cut, a.rows, rnd)
        rows += make_rows(U, sel, pool_grids(row_jobs(U, sel, u)))
        eps += ep_set(U, tr0, cut)
        stops += stop_set(U, tr0, cut, a.max_stops, rnd)
        ivs += iv_set(U, tr0, cut, a.max_intervals, rnd)
    Md.P_def = S.median(e['Pm'] for e in eps) if eps else 1.0
    log(f'donor fit: rows {len(rows)}, defrosts {len(eps)}, stops {len(stops)}, intervals {len(ivs)}')
    fit_d = fit_series(Md, DUs, (rows, eps, stops, ivs), [], a, log)
    xs = [(Md.mfrost(e['u'], e['ma'], e['mb']), e['D']) for e in eps]
    if len(xs) > 10:
        mx, my = S.fmean(x for x, _ in xs), S.fmean(y for _, y in xs)
        vx = sum((x - mx) ** 2 for x, _ in xs)
        Md.d1 = sum((x - mx) * (y - my) for x, y in xs) / vx if vx > 0 else 0.0
        Md.d0 = my - Md.d1 * mx
    res['donor_params'] = Md.dump()
    res['donor_at_bounds'] = at_bounds(Md, fit_d)
    res['donor_intervals_train'] = interval_report(Md, DUs, ivs, a.donor, DP, {})
    # 2. today's Bronze: the table fit as the build runs it (start_values --tables, Panasonic + KEYMARK, every 3rd
    #    point held out, the integration's defrost model on every point), from the leave-J-out start
    from .. import start_values as SV
    t0 = time.time()
    tfname = a.name + '_TF_today'
    try:
        SV.main(['J', '--tables', 'panasonic,keymark', '--holdout', '3', '--start-file',
                 os.path.join(os.path.dirname(os.path.dirname(__file__)), 'start_noJ.json'), '--dpd-sd', '0.69',
                 '--dpd-from', os.path.join(os.path.dirname(os.path.dirname(__file__)), 'dpd_live.json'),
                 '--name', tfname, '--iters', str(a.tf_iters), '--cache', a.cache])
    except SystemExit as e:                                   # KEYMARK missing: Panasonic only
        log(f'table fit PK failed ({e}); Panasonic only')
        SV.main(['J', '--tables', 'panasonic', '--holdout', '3', '--start-file',
                 os.path.join(os.path.dirname(os.path.dirname(__file__)), 'start_noJ.json'), '--name', tfname,
                 '--iters', str(a.tf_iters), '--cache', a.cache])
    tf = core.load_model(tfname)
    p_tf = {**RF.defaults(), **RF.from_legacy(tf['params']), '_newton': True}
    res['today_table_fit'] = {'seconds': round(time.time() - t0), 'free': tf.get('free'), 'at_bounds': tf.get('at_bounds'),
                              'common_holdout_pooled': (tf.get('common_holdout') or {}).get('pooled'),
                              'params_free': {k: tf['params'].get(k) for k in tf.get('free', [])}}
    # 3. transfer the donor's ADR-5 parts to J, physically scaled
    Mj = Model(a.driver)
    Mj.s = dict(Md.s)
    pJ = {**RF.for_hw(p_tf, 'MDC07J3E5'), '_newton': True}
    pL = {**RF.for_hw(p_noJ, UNIT_MODEL[dunits[0]]), '_newton': True}
    air_ratio = pJ.get('coil_airflow_520rpm_m3_per_s', RF.AIR_520) / pL.get('coil_airflow_520rpm_m3_per_s', RF.AIR_520)
    try:
        ref = lambda p: RF.heating(p, 45.0, 30.0, 15.0, 0.0, 85.0)
        rJ, rL = ref(pJ), ref(pL)
        pow_ratio, heat_ratio = rJ.power_kw / rL.power_kw, rJ.heat_kw / rL.heat_kw
    except Exception:
        pow_ratio = heat_ratio = 1.0
    Mj.P_def = Md.P_def * pow_ratio
    Mj.d0, Mj.d1 = Md.d0, Md.d1 / max(0.2, pow_ratio)          # melting the same frost with less power takes longer
    Mj.s['e0'] = Md.s['e0'] * air_ratio                       # coil warm-up ~ coil mass ~ coil size (airflow)
    for k in ('a_qs', 'a_qd'):
        Mj.s[k] = Md.s[k] * heat_ratio                        # heat deficits ~ capacity
    if a.driver == 'a':
        Mj.norm = Md.norm * air_ratio                         # frost at ice 1 ~ coil size; capture share as is
    else:
        Mj.s['G'] = Md.s['G'] * air_ratio                     # kg of frost at ice 1 ~ coil size; gamma as is
        Mj.norm = Md.norm
    res['transfer'] = {'airflow_ratio_J_over_donor': round(air_ratio, 4), 'power_ratio_45Hz': round(pow_ratio, 4),
                       'heat_ratio_45Hz': round(heat_ratio, 4), 'rate_table': a.donor,
                       'note': 'k_ice, beta/gamma, a_p, tau, b_stop as the donor; P_def x power ratio; d1 / power ratio; '
                               'e0, M_ice x airflow ratio; a_q x heat ratio; (b) clock with the DONOR\'s rate table'}
    # 4. J's clean coil on its tables only with the frost-cycle average (decision 13): free the table fit's set
    FREE = ('compressor_efficiency', 'efficiency_ratio_slope', 'efficiency_speed_curvature', 'coil_ua_kw_per_k',
            'plate_hex_water_ua_kw_per_k')
    from ..start_values import FREE as SVF
    rate_series = a.donor if a.driver == 'b' else 'J'
    fitpts = [x for x in tpts if not x.get('held')]
    pcur = dict(p_tf)

    def tab_cost(pc):
        tps = table_prep(fitpts, lambda hw: {**RF.for_hw(pc, hw), '_newton': True}, cond_of, rate_series, DP, MH, pool_grids, 'B')
        r = []
        for tp in tps:
            if tp is None:
                r.append(3.0)
                continue
            pr = table_pred(Mj, tp)
            r.append(3.0 if pr is None else (pr[0] - tp['pin']) / tp['pin'] / 0.05)
        return [x * huber_w(x) for x in r]
    t0 = time.time()
    lam = 1e-2
    for it in range(a.bronze_iters):
        r0 = tab_cost(pcur)
        c0 = sum(x * x for x in r0)
        J = []
        for n in FREE:
            v = pcur[n]
            h = 1e-3 * max(abs(v), 0.05)
            pcur[n] = v + h
            J.append([(x - y) / h for x, y in zip(tab_cost(pcur), r0)])
            pcur[n] = v
        m = len(FREE)
        JtJ = [[sum(J[i][k] * J[j][k] for k in range(len(r0))) for j in range(m)] for i in range(m)]
        Jtr = [sum(J[i][k] * r0[k] for k in range(len(r0))) for i in range(m)]
        ok = False
        for _ in range(6):
            A = [[JtJ[i][j] + (lam * (JtJ[i][i] + 1e-9) if i == j else 0.0) for j in range(m)] for i in range(m)]
            d = solve_lin(A, [-x for x in Jtr])
            if d is None:
                lam *= 10
                continue
            old = dict(pcur)
            for n, dv in zip(FREE, d):
                lo, hi = SVF.get(n, RF.PARAMS[n][1:3])
                pcur[n] = min(hi, max(lo, pcur[n] + dv))
            c1 = sum(x * x for x in tab_cost(pcur))
            if c1 < c0:
                lam /= 5
                ok = True
                break
            pcur = old
            lam *= 8
        log(f'  bronze table fit it {it}: {c0:.1f} -> {c1 if ok else c0:.1f}')
        if not ok:
            break
    res['adr_table_fit'] = {'seconds': round(time.time() - t0), 'params_free': {k: round(pcur[k], 5) for k in FREE},
                            'at_bounds': [k for k in FREE if pcur[k] in SVF.get(k, ())]}
    # 5. score: the J units with the Bronze clean coil, local factors from 3 weeks only
    out_scores = {}
    Ub = {}
    for u in units:
        pu = {**RF.for_hw(pcur, UNIT_MODEL[u]), '_newton': True}
        Ub[u] = rerate(Us[u], a.donor, DP) if a.driver == 'b' else copy.copy(Us[u])
        Ub[u].p = pu
    Wb = []
    jobs = []
    for w in W:
        jobs.append(((w['u'], w['kind'], w['i0']), Ub[w['u']].p, w['ret'], w['lpm'], w['air'], w['rh'], None, 'Q',
                     max(0.3, w['q_run']), (0.5, 0.65, 0.8, 0.9, 1.0, 1.12, 1.3, 1.55)))
    gb = pool_grids(jobs)
    jobs = [(k, {**RF.for_hw(p_tf, UNIT_MODEL[k[0]]), '_newton': True}, *j[2:]) for k, j in ((j[0], j) for j in jobs)]
    gt = pool_grids(jobs)
    for w in W:
        if gb.get((w['u'], w['kind'], w['i0'])) and gt.get((w['u'], w['kind'], w['i0'])):
            Wb.append(dict(w, g=gb[(w['u'], w['kind'], w['i0'])], g_tf=gt[(w['u'], w['kind'], w['i0'])], g_ship=w['g']))
    for win in a.local_windows.split(','):
        lo_, hi_ = (_ts(x) for x in win.split(':'))
        M2 = copy.deepcopy(Mj)
        lf = {u: local_factors(M2, Ub, Ub[u], lo_, hi_, a, pool_grids, rnd, log) for u in units}
        # today's Bronze locally: kA on the window's steady rows with the table-fit clean coil; the defrost level from
        # the window's counted defrosts (the integration's defrost model, J family rate)
        Atf = {}
        for u in units:
            Atf[u] = a_factors(Ub[u], lo_, hi_, {**RF.for_hw(p_tf, UNIT_MODEL[u]), '_newton': True},
                               'J', DP, pool, 600, rnd)
        extra = {
            'today_bronze_tablefit+defrost_plan': lambda w, m: a_window(dict(w, g=w['g_tf']), Atf[w['u']]['kA'], Atf[w['u']]['L'], 'J', DP, DP.HP_KWH['J'], m),
            'today_bronze_tablefit_no_defrost': lambda w, m: a_window(dict(w, g=w['g_tf']), Atf[w['u']]['kA'], 1.0, 'J', DP, DP.HP_KWH['J'], m, False),
        }
        out_scores[win] = {'local_factors_adr': lf,
                           'local_factors_today_bronze': {str(u): {k: round(v, 4) if isinstance(v, float) else v for k, v in f.items()} for u, f in Atf.items()},
                           'scores': score_windows(M2, Ub, Wb, Afac, 'J', DP, DP.HP_KWH['J'], extra)}
        ivs_test = []
        for u in units:
            ivs_test += iv_set(Ub[u], cut, Ub[u].last + 60, 400, rnd)
        out_scores[win]['intervals_test'] = interval_report(M2, Ub, ivs_test, rate_series, DP, {u: f['L'] for u, f in Atf.items()})
    res['scores'] = out_scores
    res['bronze_params'] = Mj.dump()
    if tpts:
        tps_b = table_prep(tpts, lambda hw: {**RF.for_hw(pcur, hw), '_newton': True}, cond_of, rate_series, DP, MH, pool_grids, 'BR')
        res['tables'] = table_report(Mj, tps_b, p_tf, 'Bronze: ADR table fit (today column: today\'s table fit + defrost_plan)')
    return res


# ------------------------------------------------------------------------------------------------------ summary
def _fmt(c):
    return '-' if not c or 'mape' not in c else f"{c['mape']:.1f} / {c['bias_energy_pct']:+.1f}"


def score_md(sc, title):
    L = [f'### {title}', '']
    for key, res in sc.items():
        vs = [k for k in res if k != 'n']
        L += [f'**{key}** (n {res["n"]}) — MAPE % / energy bias %', '',
              '| variant | elec all | elec -2..2 | elec >=5 | elec w/ defrost | heat all | heat -2..2 | heat >=5 |',
              '|---|---|---|---|---|---|---|---|']
        for v in vs:
            e, h = res[v]['elec'], res[v]['heat']
            L.append(f"| {v} | {_fmt(e.get('all'))} | {_fmt(e.get('-2..2'))} | {_fmt(e.get('air>=5'))} | "
                     f"{_fmt(e.get('with_defrost'))} | {_fmt(h.get('all'))} | {_fmt(h.get('-2..2'))} | {_fmt(h.get('air>=5'))} |")
        L.append('')
    return L


def summary_md(doc):
    L = [f"## {doc['what']}", '', f"runtime {doc.get('runtime_s')} s; data: " + json.dumps(doc.get('data')), '']
    r = doc['results']
    if 'silver' in r:
        s = r['silver']
        L += ['params: ' + json.dumps(s['params']), '', 'at bounds: ' + json.dumps(s['at_bounds']),
              'n: ' + json.dumps(s['n']), 'train rms: ' + json.dumps(s['train_residual_rms']),
              'held-out unit local: ' + json.dumps(s['holdout_local']), '']
        L += score_md(s['scores'], 'Silver (full train factors)')
        for win, x in s.get('local_3w', {}).items():
            L += score_md(x['scores'], f'Silver, local factors from {win} only')
        L += ['### Defrost interval (test): predicted / observed', '']
        for k, v in s['intervals_test'].items():
            L.append(f'- {k}: ' + json.dumps(v))
        if 'tables' in s:
            L += ['', '### Held-out tables', '', json.dumps(s['tables']['held_out_summary']), '',
                  'A2/A-7: ' + json.dumps([{k: x[k] for k in ('model', 'src', 'out', 'water', 'adr_pct', 'today_plan_pct', 'today_steady_pct')} for x in s['tables']['A2_A-7_all']])]
    if 'bronze' in r:
        b = r['bronze']
        L += ['donor params: ' + json.dumps(b['donor_params']), 'donor at bounds: ' + json.dumps(b['donor_at_bounds']),
              'transfer: ' + json.dumps(b['transfer']), 'today table fit: ' + json.dumps(b['today_table_fit']),
              'ADR table fit: ' + json.dumps(b['adr_table_fit']), '']
        for win, x in b['scores'].items():
            L += score_md(x['scores'], f'Bronze, local factors {win}')
            L += ['intervals: ' + json.dumps(x['intervals_test'].get('all')), '']
        if 'tables' in b:
            L += ['### Held-out tables (Bronze)', '', json.dumps(b['tables']['held_out_summary'])]
    return '\n'.join(L) + '\n'


if __name__ == '__main__':
    main()
