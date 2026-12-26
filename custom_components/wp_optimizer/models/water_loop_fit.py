"""The Water loop model's fit: the heating water's heat capacity and the emitter law (U, n) together, on the
integration's own 5-minute rows. The simulation (house_model.water_step) runs over the stretches the rows allow
(Stretches); fit_water_loop finds the values with the least error and says which are certain enough to use."""
from __future__ import annotations

import math
from typing import NamedTuple

from ..config import CFG
from .fit import DHW_MAX_KW, HEATING_KW, water_in
from .house_model import WATER_MASS_DEFAULT, WATER_SUBSTEPS, Params, water_steady
from .linalg import _ok
from .rounding import rnd

_MAX_GAP_S = CFG["fit"]["water_loop_max_gap_s"]
_SEARCH = CFG["fit"]["water_loop_search"]
_MIN_HOURS = CFG["house"]["water_min_hours"]
_EM = CFG["emitters"]
EMITTER_U_REL_SD = _EM["u_rel_sd"]                     # a fit with U less certain than this (relative) is not used
EMITTER_DESIGN_OUT = _EM["design_outdoor_c"]           # °C: Q_design = the house's heat loss there
EMITTER_DESIGN_ROOM = _EM["design_room_c"]
EMITTER_DESIGN_DT = tuple(_EM["design_dt_k"])          # K: the mean water − room at the design heat, a logical range
EMITTER_EN442 = tuple(_EM["en442_kw"])                 # kW at 50 K (EN 442 rating) without a house model yet
EMITTER_N_GRID = tuple(_EM["n_grid"])                  # the emitter exponents tried (settings.yaml: why)
EMITTER_N_MAX_SD = _EM["n_max_sd"]                     # the fitted n is used only when this certain, else the start
EMITTER_N_START = _EM["n_start"]                       # n until the fit is certain (the type is fitted, not asked)


def house_known(p: Params) -> bool:
    """A house model in use (its heat loss differs from the default): the emitter range then from its design heat."""
    return p.heat_loss > 0 and abs(p.heat_loss - CFG["model_defaults"]["heat_loss"]) > 1e-9


def emitter_range(p: Params, n: float, house_known: bool) -> tuple[float, float, str]:
    """The logical range of U (kW/K^n) for this house: the design heat Q_design (heat loss at −10 °C) delivered at
    a mean water 2–40 K above the room; without a house model yet the emitters' rating 2–60 kW at 50 K (EN 442)."""
    if house_known and p.heat_loss > 0:
        q = p.heat_loss * (EMITTER_DESIGN_ROOM - EMITTER_DESIGN_OUT)
        lo, hi = EMITTER_DESIGN_DT
        return q / hi ** n, q / lo ** n, f"Q_design {q:.1f} kW at {lo:g}-{hi:g} K"
    lo, hi = EMITTER_EN442
    return lo / 50.0 ** n, hi / 50.0 ** n, f"{lo:g}-{hi:g} kW at 50 K (EN 442; no house model yet)"


# ================================================================================================= the simulation
class Stretches:
    """The 5-minute rows as stretches the water can be simulated over, prepared once for a fit's many simulations. A
    stretch restarts after a gap, a defrost or hot water, from the measured water of a row with the heat pump
    heating."""

    def __init__(self, rows5: list[dict], p: Params):
        # (water excess at the start, [heat], [room − measured water, or None])
        self.parts: list = []
        self.days: list[int] = []                      # per compared slot, in order: its day ...
        self.heat: list[float] = []                    # ... its heat ...
        self.offset: list[float] = []                  # ... and room − measured water
        rows = sorted(rows5, key=lambda r: r["ts"])
        part = None
        for prev, r in zip(rows, rows[1:]):
            if _skip(r) or r["ts"] - prev["ts"] > _MAX_GAP_S:
                part = None
                continue
            if part is None:
                if not (_heating(prev) and _ok(prev.get("flow"), prev.get("room"))) or _skip(prev):
                    continue
                part = (water_in(p, prev) - prev["room"], [], [])
                self.parts.append(part)
            offset = None
            if _heating(r) and _ok(r.get("flow")):
                offset = r["room"] - water_in(p, r)
                self.days.append(int(r["ts"]) // 86400)
                self.heat.append(r["q"])
                self.offset.append(offset)
            part[1].append(max(0.0, r["q"]))
            part[2].append(offset)

    @property
    def hours(self) -> float:
        return len(self.days) / 12

    def errors(self, u: float, n: float, c: float) -> list[float]:
        """The simulated less the measured water (K) per compared slot, at emitter law u, n and capacity c (kWh/K):
        house_model.water_step written out, WATER_SUBSTEPS pieces per slot."""
        pieces, exp = range(max(1, WATER_SUBSTEPS)), math.exp
        n1, nu, k = n - 1.0, n * u, (1 / 12) / max(1, WATER_SUBSTEPS) / (c if c > 0 else WATER_MASS_DEFAULT)
        out = []
        for x, heat, offsets in self.parts:
            for q, offset in zip(heat, offsets):
                x0 = x
                for _ in pieces:
                    given = u * x ** n if x > 0 else 0.0
                    g = nu * (x if x > 0.3 else 0.3) ** n1
                    end = x + (q - given) / g
                    x = end + (x - end) * exp(-g * k)
                    if x < 0:
                        x = 0.0
                if offset is not None:
                    out.append(0.5 * (x0 + x) + offset)
        return out

    def result(self, p: Params, c: float) -> dict:
        """The error at p's emitter law and capacity c, also with the water always steady for the heat (rmse_steady),
        and per day: {day: [squared error sum, points]}."""
        if not self.days:
            return {"rmse": None, "rmse_steady": None, "hours": 0.0, "enough": False, "days": {}}
        errors, days = self.errors(p.emitter_u, p.emitter_n, c), {}
        for day, e in zip(self.days, errors):
            d = days.setdefault(day, [0.0, 0])
            d[0] += e * e
            d[1] += 1
        steady = [water_steady(p, q) + offset for q, offset in zip(self.heat, self.offset)]
        return {"rmse": _rms(errors), "rmse_steady": rnd(_rms(steady), "temperature"),
                "hours": rnd(self.hours, "duration"), "enough": self.hours >= _MIN_HOURS, "days": days}


def _heating(r: dict) -> bool:
    return _ok(r.get("q")) and r["q"] >= HEATING_KW


def _skip(r: dict) -> bool:
    """A defrost (the outlet below the inlet), hot water, or no room temperature or heat."""
    return ((_ok(r.get("flow_min"), r.get("inlet")) and r["flow_min"] < r["inlet"] - 1.0)
            or (_ok(r.get("dhw")) and r["dhw"] > DHW_MAX_KW) or not _ok(r.get("room"), r.get("q")))


def _squares(values) -> float:
    return sum(v * v for v in values)


def _rms(values) -> float:
    return math.sqrt(_squares(values) / len(values))


def water_loop_error(rows5: list[dict], p: Params, c: float) -> dict:
    """The simulated heating water against the measured one with p's emitter law and capacity c: Stretches.result."""
    return Stretches(rows5, p).result(p, c)


# ==================================================================================================== the search
class _Found(NamedTuple):
    """The best values at one n: U in log steps from the search's centre, the capacity, and their error."""
    log_u: float
    mass: float
    u: float
    result: dict


class _Search:
    """The U and the capacity with the least squared error at an exponent n (Levenberg-Marquardt, over the logs of
    both together). One after the other they stop too early: a larger capacity goes with a smaller U. The error can have
    more than one valley (little water with its own U, much water with another), so each exponent is searched from
    several capacities and the least error counts."""

    def __init__(self, rows: Stretches, p: Params):
        self.rows, self.p = rows, p
        self.found: dict[float, list[float]] = {}      # per exponent done: log U step, log capacity
        # kW at 12 K: it hardly changes with n
        self.output12 = (p.emitter_u * 12.0 ** p.emitter_n if p.emitter_u > 0
                         else _SEARCH["start_u"] * 12.0 ** _SEARCH["start_n"])
        self.limits = [tuple(math.log(v) for v in _SEARCH[k]) for k in ("u_factor_range", "mass_range")]
        self.first = [0.0, math.log(p.water_mass if p.water_mass and p.water_mass > 0 else WATER_MASS_DEFAULT)]

    def u(self, log_u: float, n: float) -> float:
        return self.output12 * math.exp(log_u) / 12.0 ** n

    def errors(self, at: list[float], n: float) -> list[float]:
        return self.rows.errors(self.u(at[0], n), n, math.exp(at[1]))

    def best(self, n: float) -> _Found:
        at = self.found[n] = self._least(n) if self.rows.days else self.first
        u, mass = self.u(at[0], n), math.exp(at[1])
        p = Params(**{**self.p.as_dict(), "emitter_u": u, "emitter_n": n})
        return _Found(at[0], mass, u, self.rows.result(p, mass))

    def _start(self, n: float) -> list[float]:
        """Both change smoothly with n: on the line through the two nearest exponents done."""
        near = sorted(self.found, key=lambda done: abs(done - n))[:2]
        if len(near) < 2:
            return self.found[near[0]] if near else self.first
        (a, b), part = (self.found[done] for done in near), (n - near[0]) / (near[1] - near[0])
        return [v + part * (w - v) for v, w in zip(a, b)]

    def _least(self, n: float) -> list[float]:
        near = self._start(n)
        ends: list = []
        for start in [near] + [[near[0], math.log(mass)] for mass in _SEARCH["mass_starts"]]:
            end = self._descend(n, start, [at for _, at in ends])
            if end is not None:
                ends.append(end)
        return min(ends, key=lambda end: end[0])[1]

    def _descend(self, n: float, start: list[float], known: list) -> tuple[float, list[float]] | None:
        """From start to the bottom of its valley: (the squared error there, where); None when that is a known one."""
        at = [min(high, max(low, v)) for v, (low, high) in zip(start, self.limits)]
        errors = self.errors(at, n)
        square, damping = _squares(errors), 1e-6
        for _ in range(_SEARCH["steps"]):
            slopes = [self._slope(at, i, errors, n) for i in (0, 1)]
            while True:
                to = self._step(at, slopes, errors, damping)
                new = self.errors(to, n)
                if _squares(new) <= square or damping > 1e6:
                    break
                damping *= 10.0
            gain, moved = square - _squares(new), max(abs(a - b) for a, b in zip(to, at))
            if gain < 0:
                break
            at, errors, square, damping = to, new, square - gain, damping / 10.0
            if any(max(abs(a - b) for a, b in zip(at, end)) < _SEARCH["same_valley"] for end in known):
                return None
            if moved < _SEARCH["tolerance"] or gain <= 1e-6 * square:
                break
        return square, at

    def _slope(self, at: list[float], i: int, errors: list[float], n: float) -> list[float]:
        """How each error changes with value i."""
        d = 0.001 if at[i] < self.limits[i][1] - 0.01 else -0.001
        beside = [v + d * (i == j) for j, v in enumerate(at)]
        return [(b - a) / d for a, b in zip(errors, self.errors(beside, n))]

    def _step(self, at, slopes, errors, damping) -> list[float]:
        """The damped least-squares step, within the limits; a value at its limit that would leave it stays there."""
        dot = lambda a, b: sum(x * y for x, y in zip(a, b))
        down = [-dot(s, errors) for s in slopes]
        size = [dot(s, s) * (1.0 + damping) + 1e-12 for s in slopes]
        free = [not (v <= low and g < 0 or v >= high and g > 0) for v, g, (low, high) in zip(at, down, self.limits)]
        if all(free):
            cross = dot(*slopes)
            det = size[0] * size[1] - cross * cross
            step = [(size[1] * down[0] - cross * down[1]) / det, (size[0] * down[1] - cross * down[0]) / det]
        else:
            step = [g / s if f else 0.0 for g, s, f in zip(down, size, free)]
        return [min(high, max(low, v + dv)) for v, dv, (low, high) in zip(at, step, self.limits)]

    def u_rel_sd(self, found: _Found, n: float) -> float | None:
        """U's relative standard error: a parabola in the squared error through U × e^±h; None when flat."""
        h = 0.05
        y0, below, above = (_rms(self.errors([found.log_u + d, math.log(found.mass)], n)) ** 2 for d in (0.0, -h, h))
        a = (above + below - 2 * y0) / (2 * h * h)
        hours = found.result["hours"]
        return math.sqrt(y0) / math.sqrt(hours * a) if a > 0 and hours > 0 else None


def _best_n(scores: dict) -> float:
    """The n of the least error over the grid, refined by a parabola through the best point and its neighbours
    (at the grid's edge: the edge)."""
    ns = sorted(scores)
    k = min(range(len(ns)), key=lambda i: scores[ns[i]])
    if k == 0 or k == len(ns) - 1:
        return ns[k]
    (x0, x1, _), (y0, y1, y2) = ns[k - 1:k + 2], [scores[x] for x in ns[k - 1:k + 2]]
    den = (y0 - 2 * y1 + y2)
    return x1 if den <= 0 else x1 + 0.5 * (x1 - x0) * (y0 - y2) / den


def emitter_n_spread(days_by_n: dict) -> tuple[float | None, bool]:
    """The fitted n's uncertainty by leaving one day out (jackknife): per day the best n (_best_n) on the other days'
    errors (days_by_n: {n: {day: [squared error sum, points]}} at each n's fit),
    sd = √((D−1)/D · Σ(n_i − n̄)²).
    → (sd, at_edge): sd None with fewer than 3 days; at_edge when the best n over all days lies at the grid's edge
    (then n is not determined: the gate fails)."""
    ns = sorted(days_by_n)
    if len(ns) < 3:
        return None, False
    tot = {n: [sum(v[0] for v in days_by_n[n].values()), sum(v[1] for v in days_by_n[n].values())] for n in ns}
    if any(t[1] == 0 for t in tot.values()):
        return None, False
    full = {n: tot[n][0] / tot[n][1] for n in ns}
    k = min(ns, key=full.get)
    at_edge = k in (ns[0], ns[-1])
    days = sorted(set().union(*[set(days_by_n[n]) for n in ns]))
    if len(days) < 3:
        return None, at_edge
    est = []
    for d in days:
        sc = {}
        for n in ns:
            e, c = days_by_n[n].get(d, [0.0, 0])
            if tot[n][1] - c <= 0:
                break
            sc[n] = (tot[n][0] - e) / (tot[n][1] - c)
        else:
            est.append(_best_n(sc))
    if len(est) < 3:
        return None, at_edge
    m = sum(est) / len(est)
    return math.sqrt((len(est) - 1) / len(est) * sum((x - m) ** 2 for x in est)), at_edge


# ======================================================================================================= the fit
_NONE = {"water_mass": None, "emitter_u": None, "emitter_n": None, "emitter_u_ok": False, "emitter_n_ok": False,
         "hours": 0.0, "why": "no heating in the 5-minute history"}


def fit_water_loop(rows5: list[dict], p: Params, n_default: float | None = None, fit_n: bool = True,
                   house_known: bool = False) -> dict:
    """The Water loop model's one fit: the water's heat capacity, the emitter law's U and its exponent n together on
    5-minute rows. n (fit_n: over EMITTER_N_GRID) is used when certain to ±EMITTER_N_MAX_SD (emitter_n_spread) and not
    at the range's edge, else n_default (EMITTER_N_START, the last certain fit, or the override's). U is used within the
    logical range for the house (emitter_range) and certain to ±EMITTER_U_REL_SD; else not in use (the House model
    takes the measured heat: the bootstrap). On the developer's 7 days (excess 5-13 K) the 1 h return error by n:
    1.0 0.91 K, 1.1 0.79, 1.3 0.66, 1.4 0.65.
    Returns {"water_mass", "emitter_u", "emitter_n" (None where not usable), "emitter_u_fitted", "emitter_u_rel_sd",
    "emitter_u_ok", "range", "range_from", "why", "emitter_n_fitted", "emitter_n_sd", "emitter_n_at_edge",
    "emitter_n_ok", "n_from", "n_scores", "rmse", "rmse_steady", "hours"}."""
    n_default = p.emitter_n if n_default is None else n_default
    # the water as its own store: the joint fit's start
    p = Params(**{**p.as_dict(), "unit": p.unit, "water_resistance": 0.0})
    search = _Search(Stretches(rows5, p), p)
    fits = {n: search.best(n) for n in (EMITTER_N_GRID if fit_n else ())}
    fits = {n: found for n, found in fits.items() if found.result["rmse"] is not None}
    scores = {n: rnd(found.result["rmse"], "temperature") for n, found in fits.items()}
    of_n = _judge_n({n: found.result for n, found in fits.items()}, fit_n, n_default)
    n = of_n["emitter_n"]
    if n not in fits:
        fits[n] = search.best(n)
    found = fits[n]
    r = found.result
    if r["rmse"] is None:
        return {**_NONE, "n_scores": scores}
    return {**of_n, **_judge_u(p, n, found, search.u_rel_sd(found, n), house_known), "n_scores": scores,
            "water_mass": rnd(found.mass, "parameter") if r["enough"] else None,
            "rmse": rnd(r["rmse"], "temperature"), "rmse_steady": r["rmse_steady"], "hours": r["hours"]}


def _judge_n(results: dict, fit_n: bool, n_default: float) -> dict:
    """Which n to use: the best of the fits ({n: Stretches.result}) when certain, else n_default, and why."""
    n_fit = min(results, key=lambda n: results[n]["rmse"]) if results else None
    sd, at_edge = emitter_n_spread({n: r["days"] for n, r in results.items()}) if results else (None, False)
    ok = n_fit is not None and not at_edge and sd is not None and sd <= EMITTER_N_MAX_SD
    if ok:
        n_from = f"fitted, ± {sd:.2f} (leave one day out)"
    elif not fit_n:
        n_from = f"{n_default:g}, not fitted"
    else:
        why = "at the range's edge" if at_edge else "uncertain" if sd is None else f"± {sd:.2f} > {EMITTER_N_MAX_SD:g}"
        n_from = f"{n_default:g} until fitted; fitted n {n_fit} not used: {why}"
    return {"emitter_n": n_fit if ok else n_default, "emitter_n_fitted": n_fit, "emitter_n_ok": ok, "n_from": n_from,
            "emitter_n_sd": None if sd is None else rnd(sd, "parameter"), "emitter_n_at_edge": at_edge}


def _judge_u(p: Params, n: float, found: _Found, rel_sd: float | None, house_known: bool) -> dict:
    """Whether the fitted U can be used, and why not."""
    low, high, what = emitter_range(p, n, house_known)
    why = None
    if not found.result["enough"]:
        why = f"too little heating ({found.result['hours']} h)"
    elif rel_sd is None or rel_sd > EMITTER_U_REL_SD:
        why = "U uncertain" + ("" if rel_sd is None else f" (±{100 * rel_sd:.0f} % > {100 * EMITTER_U_REL_SD:.0f} %)")
    elif not low <= found.u <= high:
        why = f"U {found.u:.3f} outside {low:.3f}-{high:.3f} ({what})"
    u = rnd(found.u, "parameter")
    return {"emitter_u": u if why is None else None, "emitter_u_fitted": u, "emitter_u_ok": why is None, "why": why,
            "emitter_u_rel_sd": None if rel_sd is None else rnd(rel_sd, "parameter"),
            "range": [rnd(low, "parameter"), rnd(high, "parameter")], "range_from": what}
