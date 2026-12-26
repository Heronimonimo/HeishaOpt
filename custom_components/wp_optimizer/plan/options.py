"""The choices from one state of the plan, with their cost: heat pump off, on at its best heat, the second heat source, a hot-water
run. The forward pass reads them, and so does the reference backward pass (reference_values: slow and simple, for the tests)."""
from __future__ import annotations

import bisect
import math

import numpy as np

from ..config import CFG
from ..models.house_model import water_steady, water_step
from .plan_types import Step
from .state_space import GRID_STEP, StateSpace, tank_floor_penalty, timers
from .step_physics import TIE_BREAK, rise_function, StepPhysics

_P = CFG["plan"]
START_TIE_KWH = _P["start_tie_kwh"]  # kWh of electricity (at the step's price) per compressor start: prefers fewer starts
SEARCH_TOL = _P["search_tol_kw"]     # kW: the backward pass tries the heat in levels at most this far apart ...
LEVELS_MAX = _P["search_levels_max"]  # ... at most this many; the forward pass searches it to a quarter of the tolerance
INF = float("inf")
BIG = 1e9                             # an impossible state's value in the arithmetic (INF · 0 would be no number)


def value_at(sp: StateSpace):
    """vat(V, base, d, x, t, y): the value at timer base, drop d, water excess x, room t and tank y (linear between
    the nodes; below the grid, and below the tank axis, the terminal penalty per K)."""
    pen_lo = sp.pen_lo
    lo, G, A, ND, NW, XN, NT, TN = sp.lo, sp.G, sp.A, sp.ND, sp.NW, sp.XN, sp.NT, sp.TN

    NWND = sp.NC

    def weights(d: float, x: float, t: float, yt: float = 0.0):
        """The interpolation weights at drop d, water excess x, room t and tank y: (grid index, fraction, penalty below
        the grid, ((row offset, weight), ...), penalty below the tank axis or None); the same for every target
        state."""
        xg = (t - lo) / GRID_STEP
        if xg <= 0:
            i, f, extra = 0, 0.0, -xg * GRID_STEP * pen_lo
        elif xg >= G - 1:
            i, f, extra = G - 2, 1.0, 0.0
        else:
            i = int(xg)
            f, extra = xg - i, 0.0
        if ND > 1:
            y = -d / A * (ND - 1)
            y = 0.0 if y < 0 else (ND - 1.0 if y > ND - 1 else y)
            jd = int(y)
            if jd > ND - 2:
                jd = ND - 2
            dws = ((jd, 1.0 - (y - jd)), (jd + 1, y - jd))
        else:
            dws = ((0, 1.0),)
        if NW > 1:
            if x <= 0:
                w, fw = 0, 0.0
            elif x >= XN[-1]:
                w, fw = NW - 2, 1.0
            else:
                w = bisect.bisect_right(XN, x) - 1
                fw = (x - XN[w]) / (XN[w + 1] - XN[w])
            wws = ((w, 1.0 - fw), (w + 1, fw))
        else:
            wws = ((0, 1.0),)
        if NT == 1:
            return i, f, extra, tuple((jd * NW + w, wd * ww) for jd, wd in dws if wd != 0.0 for w, ww in wws if ww != 0.0), None
        if yt <= TN[0]:                                # below the tank axis: its lowest node + the penalty per K
            it, ft, ext = 0, 0.0, (TN[0] - yt) * pen_lo
        elif yt >= TN[-1]:
            it, ft, ext = NT - 2, 1.0, 0.0
        else:
            it = bisect.bisect_right(TN, yt) - 1
            ft, ext = (yt - TN[it]) / (TN[it + 1] - TN[it]), 0.0
        tws = ((it, 1.0 - ft), (it + 1, ft))
        return i, f, extra, tuple(((jd * NW + w) * NT + jt, wd * ww * wt) for jd, wd in dws if wd != 0.0
                                  for w, ww in wws if ww != 0.0 for jt, wt in tws if wt != 0.0), ext

    def vat_w(Vl: list, base: int, W) -> float:
        """The value at timer base with the weights W (weights())."""
        i, f, extra, comb, ext = W
        b0 = base * NWND
        v = 0.0
        g = 1 - f
        for off, wt in comb:
            row = Vl[b0 + off]
            v += wt * (row[i] * g + row[i + 1] * f)
        return v + extra if ext is None else v + extra + ext

    def vat(Vl: list, base: int, d: float, x: float, t: float, y: float = 0.0) -> float:
        return vat_w(Vl, base, weights(d, x, t, y))

    vat.weights, vat.at = weights, vat_w
    return vat


def _soft_pen(d: float, w: float) -> float:
    return 0.0 if d <= 0 else (d if w <= 1e-6 else (d * d / (2 * w) if d <= w else d - w / 2))   # soft_penalty


def heat_levels(qlo: float, qhi: float) -> list[float]:
    """The heats the backward pass tries in a step: from minimum load to the maximum at most SEARCH_TOL apart (a wide
    range: LEVELS_MAX of them)."""
    if qhi - qlo < SEARCH_TOL:
        return [qlo]
    n = min(LEVELS_MAX, int(math.ceil((qhi - qlo) / SEARCH_TOL - 1e-9)) + 1)
    return [qlo + (qhi - qlo) * j / (n - 1) for j in range(n)]


def make_options(sp: StateSpace, vat):
    """options(pr, k, m, mb, t, x, d, Vn, tol, cache, y, rt) → every allowed action from timer state (m, mb) and run
    timer rt at room t, water excess x, drop d and tank y: [(value, q, b, m2, mb2, start, stage, tank)], with the heat
    pump's best continuous heat per action; tank: None without a tank, else (a Tank run, next tank, next run timer,
    the run's kW, the share of the step it runs)."""
    p, s, wtab = sp.p, sp.s, sp.wtab
    trans, btrans, ridx, factors = timers(sp)
    R, MB, ND, blev, water, TR, tk = sp.R, sp.MB, sp.ND, sp.blev, sp.water, sp.TR, sp.tank
    WT_DT = sp.wt_dt
    rise_of = rise_function(p)
    weights, vat_w = vat.weights, vat.at
    fac = [factors(r) for r in range(R + 1)]           # the start-up profile's (heat, electricity) fractions
    source_room, flow_max, flow_min, boiler_flow_max, off_kw = (s.source_room, s.flow_max, s.flow_min,
                                                               s.boiler_flow_max, s.off_kw)
    penalty = s.below_min_penalty

    def stage(pr, q: float, r: int, t: float, x: float, d: float, b: float = 0.0, pel_t: float | None = None):
        """One step from room t, water excess x, drop d with heat pump heat q (ramp step r) and second-source heat b
        (into the water, or with s.source_room straight into the room): (energy cost, comfort, next room, next water
        excess, next drop, (flow, cop, pel), source flow) or None. pel_t: a Tank run's electricity (q 0: the house
        gets no heat pump heat, the compressor runs for the tank)."""
        st = pr.st
        hf, ef = fac[r] if q > 0 else (1.0, 1.0)
        qe = q * hf
        b_room = b if source_room else 0.0
        qin = qe + (b - b_room)
        rise = rise_of(qin)                            # the outlet above the water's mean while heating (outlet_rise)
        if water:
            x2, qroom = wtab(x, qin) if st.dt_h == WT_DT else water_step(p, x, qin, st.dt_h)
            flow_end = t + x2 + rise
            f_cop = t + 0.5 * (x + x2) + rise
        else:
            x2 = water_steady(p, qin)
            qroom = qin
            flow_end = f_cop = t + x2 + rise
        if qin > 0 and flow_end > (boiler_flow_max if qin - qe > 0 and q <= 0 else flow_max) + 1e-9:
            return None
        if q > 0:
            f_cop = (f_cop if f_cop >= flow_min else flow_min) if not water else f_cop
            c = pr.cop_at(q, f_cop)
            pel = q / c * ef + st.aux_on_kw            # the ramp's electricity fraction of the full heat's
        elif pel_t is not None:
            c, pel = 0.0, pel_t + st.aux_on_kw
        else:
            c, pel = 0.0, off_kw + st.aux_off_kw
        t2 = pr.a * t + pr.b * (qroom + b_room) + pr.c
        d2 = (pr.d_off if q <= 0 and b <= 0 else pr.d_on)(d) if ND > 1 else 0.0
        dt_h = st.dt_h
        cost = st.price * pel * dt_h + pr.src_eur * b * dt_h
        tc = t2 + d2                                   # comfort_cost, inlined
        com = penalty * (_soft_pen(st.tmin - tc, pr.w_lo) + _soft_pen(tc - st.tmax, pr.w_hi)) * dt_h \
            + TIE_BREAK * (qin + b_room) * dt_h
        flow_out = (flow_end if flow_end >= flow_min else flow_min) if q > 0 else None
        bflow = (flow_min if flow_min >= flow_end else flow_end) if b > 0 and not source_room else None
        return cost, com, t2, (t + x2) - t2, d2, (flow_out, c, pel), bflow, qe

    def best_q(pr, r: int, t: float, x: float, d: float, Vn: list, base2: int, tol: float, b: float = 0.0,
               memo: dict | None = None, yn: float = 0.0, levels: bool = False):
        """The best continuous heat for staying / turning on into state base2 (with second-source heat b alongside):
        (value, q, stage) or None. memo: the stage results at this room, water and drop, shared by every target state
        (a stage does not depend on it; every search starts at the same heats). levels: the best of heat_levels() and the
        highest feasible heat instead of the search (the backward pass)."""
        qa, qb = pr.qlo, pr.qhi
        if qb <= 0:
            return None

        mq = None if memo is None else memo.get((r, b))
        if memo is not None and mq is None:
            mq = memo[(r, b)] = {}

        def val(q):
            if mq is None:
                sp = stage(pr, q, r, t, x, d, b)
                W = None if sp is None else weights(sp[4], sp[3], sp[2], yn)
            else:
                e = mq.get(q)
                if e is None:
                    sp = stage(pr, q, r, t, x, d, b)
                    e = mq[q] = (sp, None if sp is None else weights(sp[4], sp[3], sp[2], yn))
                sp, W = e
            if sp is None:
                return INF, None
            return sp[0] + sp[1] + vat_w(Vn, base2, W), sp

        va, spa = val(qa)
        if levels:
            best = None
            top = heat_levels(qa, qb)
            if len(top) > 1 and spa is not None and val(qb)[1] is None:
                ok_, bad = qa, qb
                for _ in range(8):
                    mid = 0.5 * (ok_ + bad)
                    ok_, bad = (ok_, mid) if val(mid)[1] is None else (mid, bad)
                top.append(ok_)
            for q in top:
                v, sp_ = val(q)
                if sp_ is not None and (best is None or v < best[0]):
                    best = (v, q, sp_)
            return best
        if qb - qa < tol:
            return (va, qa, spa) if spa is not None else None
        vb, spb = val(qb)
        if spb is None:                                # beyond the flow limit at full heat: find the highest feasible
            if spa is None:
                return None
            ok_, bad = qa, qb
            for _ in range(8):
                mid = 0.5 * (ok_ + bad)
                if val(mid)[1] is None:
                    bad = mid
                else:
                    ok_ = mid
            qb = ok_
            vb, spb = val(qb)
        if spa is None:
            return (vb, qb, spb) if spb is not None else None
        g = 0.6180339887
        c1, c2 = qb - g * (qb - qa), qa + g * (qb - qa)
        v1, s1 = val(c1)
        v2, s2 = val(c2)
        while qb - qa > tol:
            if v1 <= v2:
                qb, c2, v2, s2 = c2, c1, v1, s1
                c1 = qb - g * (qb - qa)
                v1, s1 = val(c1)
            else:
                qa, c1, v1, s1 = c1, c2, v2, s2
                c2 = qa + g * (qb - qa)
                v2, s2 = val(c2)
        best = None
        for c in ((va, pr.qlo, spa), (vb, qb, spb), (v1, c1, s1), (v2, c2, s2)):
            if c[2] is not None and (best is None or c[0] < best[0]):    # the first of equal values, as min()
                best = c
        return best

    def options(pr, k: int, m: int, mb: int, t: float, x: float, d: float, Vn: list, tol: float, cache: dict,
                y: float = 0.0, rt: int = 0, levels: bool = False):
        """All allowed actions from timer state (m, mb) and run timer rt: [(value, q, b, m2, mb2, start, stage, tank)]."""
        out = []
        start_cost = START_TIE_KWH * pr.st.price
        memo = cache.get(None)
        if memo is None:
            memo = cache[None] = {}
        if tk is not None:
            # the tank: it falls in a house step; a run (allowed in the step and below the target) gains, up to the
            # target, where the heat pump ends it. Within the Minimum run time the run goes on, unless it may not run
            # (the power limit, the target) or the room is below its hard minimum (ADR-0012 decision 4)
            hm = pr.st.hmin
            gk = tk.gain[k]
            can_run = gk > 0 and y < tk.top - tk.below_k
            y1 = y - (tk.fall[k] + tk.fall2[k] * max(0.0, y - tk.target))
            # a run may end at the Normal tank target also within the Minimum run time (as before Tank preloading,
            # when the heat pump ended it there): going on above it is the plan's choice, never forced
            house = rt == 0 or rt == TR - 1 or not can_run or y >= tk.target - tk.below_k or (hm is not None and t + d < hm)
            tkh = (False, y1, 0, 0.0, 0.0)
            # outside the hot-water hours: only a tank about to fall below its floor (a run within its Minimum run
            # time goes on)
            late = 0.0
            if tk.start_ok is not None and not (tk.start_ok[k] if rt == 0 else rt < TR - 1 or tk.go_ok[k]):
                can_run = can_run and y1 < tk.floor + tk.rescue_k
                late = tk.rescue_eur if rt == 0 else 0.0
        else:
            can_run, y1, house, tkh, late = False, 0.0, True, None, 0.0
        for b in (blev if house else ()):
            mb2 = btrans(mb, b > 0)
            if mb2 is None:
                continue
            m2, start = trans(m, False)                # heat pump off (boiler b or nothing)
            if m2 is not None:
                key = ("off", m2, mb2, b)
                if key not in cache:
                    mq = memo.get((R, b))              # the stage itself is the same for every target state
                    if mq is None:
                        mq = memo[(R, b)] = {}
                    e = mq.get(0.0)
                    if e is None:
                        sp = stage(pr, 0.0, R, t, x, d, b)
                        e = mq[0.0] = (sp, None if sp is None else weights(sp[4], sp[3], sp[2], y1))
                    sp, W = e
                    cache[key] = None if sp is None else (sp[0] + sp[1] + vat_w(Vn, (m2 * MB + mb2) * TR, W), 0.0, sp)
                if cache[key] is not None:
                    out.append((cache[key][0], 0.0, b, m2, mb2, False, cache[key][2], tkh))
            m2, start = trans(m, True)                 # heat pump on
            if m2 is None:
                continue
            r = ridx(m2)
            if b > 0:
                # both at once: a room source always may, a water source with Hybrid: ... may run at the same time.
                # The heat pump gets its best heat alongside the source's (until 0.28 it was fixed at its maximum,
                # which a water source's extra heat made infeasible: the warmer water cut the heat pump's capacity
                # below it, so "both" never came out)
                if not (s.source_room or s.hybrid_parallel):
                    continue
                key = ("both", m2, mb2, b, r)
                if key not in cache:
                    cache[key] = best_q(pr, r, t, x, d, Vn, (m2 * MB + mb2) * TR, tol, b, memo, y1, levels)
            else:
                key = ("on", m2, mb2, r)
                if key not in cache:
                    cache[key] = best_q(pr, r, t, x, d, Vn, (m2 * MB + mb2) * TR, tol, 0.0, memo, y1, levels)
            if cache[key] is not None:
                # a start (only from off: m2 == noff) costs a little electricity, so a plan that only differs by an extra
                # stop and start keeps running (the start's own loss; with a flat price the decisive tie-breaker)
                v = cache[key][0] + (start_cost if start else 0.0)
                out.append((v, cache[key][1], b, m2, mb2, start, cache[key][2], tkh))
        if can_run:
            m2, start = trans(m, True)                 # a Tank run: the compressor on, the house gets no heat pump heat
            if m2 is not None:
                y2 = y1 + gk
                if y2 >= tk.top:                       # the heat pump ends the run at its target: a partial step
                    frac, y2, r2 = (tk.top - y1) / gk, tk.top, 0
                else:
                    frac, r2 = 1.0, (rt + 1 if rt + 1 < TR - 1 else TR - 1)
                pel_t = (tk.pel0[k] + tk.pel1[k] * (y - tk.target) + tk.pel2[k] * max(0.0, y - tk.target)) * frac
                sw = (1.0 if start else 0.0) + (1.0 if rt == 0 else 0.0)
                for b in blev:
                    mb2 = btrans(mb, b > 0)
                    if mb2 is None or (b > 0 and not (s.source_room or s.hybrid_parallel)):
                        continue
                    key = ("tank", b)
                    if key not in cache:
                        sp = stage(pr, 0.0, R, t, x, d, b, pel_t)
                        cache[key] = None if sp is None else (sp, weights(sp[4], sp[3], sp[2], y2))
                    if cache[key] is not None:
                        sp, W = cache[key]
                        # each run piece costs a valve switch like a start, and a start when the compressor was off
                        v = sp[0] + sp[1] + vat_w(Vn, (m2 * MB + mb2) * TR + r2, W) + start_cost * sw + late
                        out.append((v, 0.0, b, m2, mb2, start, sp, (True, y2, r2, pel_t, frac)))
        return out

    return options


class ReferenceValues(list):
    """reference_values()' result: per step the values (state index, room), read by the forward pass as PlanValues is."""

    def at(self, k: int, *_state) -> list:
        return [[min(v, BIG) for v in row] for row in self[k]]


def reference_values(sp: StateSpace, steps: list[Step], mnom: list, options, V_end) -> ReferenceValues:
    """The reference backward pass in pure Python through options() (the numpy pass _backward must give the same
    values: tests/test_plan_numpy.py): the value of every state at every step (Vs[k]: per state index a row over the
    grid)."""
    p, s = sp.p, sp.s
    V_end = V_end.tolist() if isinstance(V_end, np.ndarray) else V_end
    M, MB, ND, NW, NS, G, DL, XN, grid = sp.M, sp.MB, sp.ND, sp.NW, sp.NS, sp.G, sp.DL, sp.XN, sp.grid
    NT, TN, TR, NC = sp.NT, sp.TN, sp.TR, sp.NC
    Vs = [None] * (len(steps) + 1)
    Vs[len(steps)] = V_end
    for k in range(len(steps) - 1, -1, -1):
        pr = StepPhysics(p, s, sp.A, steps[k], mnom[k], sp.cop_memo)
        Vn = [[min(v, BIG) for v in row] for row in Vs[k + 1]]
        Vk = [None] * NS
        fl = tank_floor_penalty(sp, steps[k])
        for jd in range(ND):
            d = DL[jd]
            for w in range(NW):
                x = XN[w]
                for it in range(NT):
                    y = TN[it]
                    rows = [(m, mb, r, [INF] * G) for m in range(M) for mb in range(MB) for r in range(TR)]
                    for m, mb, r, row in rows:
                        Vk[((m * MB + mb) * TR + r) * NC + (jd * NW + w) * NT + it] = row
                    for i in range(G):
                        t = grid[i]
                        cache = {}
                        for m, mb, r, row in rows:
                            opts = options(pr, k, m, mb, t, x, d, Vn, SEARCH_TOL, cache, y, r, True)
                            if opts:
                                v = opts[0][0]
                                for o in opts:
                                    if o[0] < v:
                                        v = o[0]
                                row[i] = v if v < BIG / 1e3 else INF
                    if fl is not None:                 # the tank below its floor: the penalty for being there
                        for m, mb, r, row in rows:
                            row[:] = [v + fl[it] for v in row]
        Vs[k] = Vk
    return ReferenceValues(Vs)
