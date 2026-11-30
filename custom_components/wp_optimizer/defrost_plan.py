"""When to force a defrost: as early as it pays, never later than the heat pump's own rule.

Frost builds up while the compressor runs and lowers the COP; on the house this was built on,
by about 0.09 per hour since the last defrost (after correcting for outdoor temperature,
frequency and flow temperature). The plan's COP model already holds the *average* frost effect,
so a step's COP is shifted by  loss · (average age − actual age),  with the average age half the
natural interval between defrosts. A defrost costs its own electricity plus the heat it takes
from the circuit, which has to be made again at the step's COP.

The natural defrost (the heat pump's rule) is predicted by the frost model; forcing one earlier
resets the age. Of the moments before the natural one, the cheapest schedule is chosen, if it
saves at least `min_saving` over leaving it to the heat pump. The plan itself is not changed:
this is advice, like the water target.
"""
from __future__ import annotations

from .defrost import rate_per_h

DT_H = 0.25


def _simulate(steps: list[dict], dmodel: dict, age0: float | None, to_nat0: float | None,
              loss: float, first_k: int | None, every_h: float | None) -> tuple[float, dict[int, str]]:
    """Extra cost (€) relative to the plan, and the defrost marks per step index. Policy: a forced
    defrost at step first_k, and after that one whenever the frost is every_h hours old; the heat
    pump's own (natural) defrost whenever it comes first."""
    age, to_nat = age0, to_nat0
    cost, marks = 0.0, {}
    forced_once = False
    el_kwh, heat_kwh = dmodel.get("el_kwh", 0.1), abs(dmodel.get("heat_kwh", 0.2))
    for k, x in enumerate(steps):
        q, cop, price = x.get("q_set") or 0.0, x.get("cop") or 0.0, x.get("price") or 0.0
        if q <= 0 or cop <= 0:
            continue                                   # frost only builds while heating
        r = rate_per_h(dmodel, x["t_out"], q)
        if r <= 0:
            age, to_nat = 0.0, None                    # no frost at this temperature
            continue
        interval = 1.0 / r
        if age is None:
            age = interval / 2                         # unknown: assume the average
        if to_nat is None:
            to_nat = max(0.0, interval - age)
        forced = (k == first_k) or (forced_once and every_h is not None and age >= every_h)
        event = "natural" if to_nat <= 0 else ("forced" if forced else None)
        if event:
            cost += price * (el_kwh + heat_kwh / cop)
            marks[k] = event
            forced_once = forced_once or event == "forced"
            age, to_nat = 0.0, interval
        cop_eff = max(1.0, cop + loss * (interval / 2 - age))
        cost += price * q * DT_H * (1.0 / cop_eff - 1.0 / cop)
        age += DT_H
        to_nat -= DT_H
    return cost, marks


def _ages(steps: list[dict], dmodel: dict, age0: float | None, to_nat0: float | None) -> list[float | None]:
    """Frost age at each step without forcing (None where not heating / no frost)."""
    out, age, to_nat = [], age0, to_nat0
    for x in steps:
        q = x.get("q_set") or 0.0
        r = rate_per_h(dmodel, x["t_out"], q) if q > 0 and (x.get("cop") or 0) > 0 else 0.0
        if r <= 0:
            out.append(None)
            if q > 0:
                age, to_nat = 0.0, None
            continue
        if age is None:
            age = 0.5 / r
        if to_nat is None:
            to_nat = max(0.0, 1.0 / r - age)
        if to_nat <= 0:
            age, to_nat = 0.0, 1.0 / r
        out.append(age)
        age += DT_H
        to_nat -= DT_H
    return out


def plan_defrost(steps: list[dict], now_ts: float, last_end_ts: float | None, natural_min: float | None,
                 dmodel: dict | None, loss_per_h: float, min_age_h: float = 0.75,
                 min_saving: float = 0.01) -> dict:
    """steps: plan step dicts (ts, q_set, cop, price, t_out), 15 minutes each. Marks each step's
    'defrost' ('forced' / 'natural' / None) for the chosen schedule and returns the advice."""
    out = {"force_at": None, "saving_eur": 0.0, "natural_at": None, "age_h": None}
    for x in steps:
        x["defrost"] = None
    if not dmodel or not steps or loss_per_h < 0:
        return out
    age0 = None if last_end_ts is None else max(0.0, (now_ts - last_end_ts) / 3600)
    to_nat0 = None if natural_min is None else natural_min / 60
    out["age_h"] = None if age0 is None else round(age0, 2)
    base, base_marks = _simulate(steps, dmodel, age0, to_nat0, loss_per_h, None, None)
    first_nat = min((k for k, e in base_marks.items() if e == "natural"), default=len(steps))
    if first_nat < len(steps):
        out["natural_at"] = steps[first_nat]["ts"]
    ages = _ages(steps, dmodel, age0, to_nat0)
    best, best_k, best_marks = base, None, base_marks
    for every in [min_age_h + 0.25 * i for i in range(int((8 - min_age_h) / 0.25) + 1)]:
        first = next((k for k in range(first_nat) if ages[k] is not None and ages[k] >= every), None)
        if first is None:
            continue
        lo, hi = max(0, first - 4), min(first_nat, first + 5)      # up to an hour earlier or later, never after the natural one
        for k in range(lo, hi):
            if ages[k] is None or ages[k] < min_age_h:
                continue
            c, m = _simulate(steps, dmodel, age0, to_nat0, loss_per_h, k, every)
            if c < best - 1e-9:
                best, best_k, best_marks = c, k, m
    if best_k is not None and base - best >= min_saving:
        out["force_at"], out["saving_eur"] = steps[best_k]["ts"], round(base - best, 3)
        marks = best_marks
    else:
        marks = base_marks
    for k, e in marks.items():
        steps[k]["defrost"] = e
    return out
