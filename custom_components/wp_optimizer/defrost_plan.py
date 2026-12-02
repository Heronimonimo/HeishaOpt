"""When to force a defrost: as early as it pays, never later than the heat pump's own rule.

Ice on the coil lowers the COP. The ice is tracked as a fraction: 0 right after a defrost and 1 when
the deice rule triggers, so it grows by dt / interval while heating (the interval between natural
defrosts comes from the frost model: short in wet cold, long in mild weather). The COP loss at full
ice is  loss_per_h · REF_INTERVAL_H : on a 5 kW monobloc the COP fell by about 0.09 per hour
since a defrost, measured where defrosts came about every 1.5 h. The plan's COP model already holds
the *average* effect, so a step's COP is shifted by  L · (0.5 − ice).  A defrost costs its own
electricity plus the heat it takes from the circuit, made again at the step's COP.

The policy "force when the ice reaches x" (the first one up to an hour earlier or later, to a cheaper
moment, never after the natural one) is compared with leaving it to the heat pump; the cheapest is
advised if it saves at least `min_saving`. The plan itself is not changed: this is advice.
"""
from __future__ import annotations

from .defrost import rate_per_h

DT_H = 0.25
REF_INTERVAL_H = 1.5                  # natural interval where the COP loss per hour was measured


def _simulate(steps: list[dict], dmodel: dict, ice0: float | None, loss: float,
              first_k: int | None, every: float | None) -> tuple[float, dict[int, str]]:
    """Extra cost (€) relative to the plan, and the defrost marks per step index. Policy: a forced
    defrost at step first_k, after that one whenever the ice reaches `every`; the heat pump's own
    (natural) defrost whenever the ice reaches 1 first."""
    ice, cost, marks, forced_once = ice0, 0.0, {}, False
    el_kwh, heat_kwh = dmodel.get("el_kwh", 0.1), abs(dmodel.get("heat_kwh", 0.2))
    full = loss * REF_INTERVAL_H
    for k, x in enumerate(steps):
        q, cop, price = x.get("q_set") or 0.0, x.get("cop") or 0.0, x.get("price") or 0.0
        if q <= 0 or cop <= 0:
            continue                                   # ice only grows while heating
        r = rate_per_h(dmodel, x["t_out"], q, x.get("rh"))
        if r <= 0:
            ice = 0.0                                  # no frost at this temperature
            continue
        if ice is None:
            ice = 0.5
        forced = (k == first_k) or (forced_once and every is not None and ice >= every)
        event = "natural" if ice >= 1.0 else ("forced" if forced else None)
        if event:
            cost += price * (el_kwh + heat_kwh / cop)
            marks[k] = event
            forced_once = forced_once or event == "forced"
            ice = 0.0
        cop_eff = max(1.0, cop + full * (0.5 - ice))
        cost += price * q * DT_H * (1.0 / cop_eff - 1.0 / cop)
        ice += DT_H * r
    return cost, marks


def _ices(steps: list[dict], dmodel: dict, ice0: float | None) -> list[float | None]:
    """Ice fraction at each step without forcing (None where not heating / no frost)."""
    out, ice = [], ice0
    for x in steps:
        q = x.get("q_set") or 0.0
        r = rate_per_h(dmodel, x["t_out"], q, x.get("rh")) if q > 0 and (x.get("cop") or 0) > 0 else 0.0
        if r <= 0:
            out.append(None)
            if q > 0:
                ice = 0.0
            continue
        if ice is None:
            ice = 0.5
        if ice >= 1.0:
            ice = 0.0
        out.append(ice)
        ice += DT_H * r
    return out


def plan_defrost(steps: list[dict], now_ts: float, last_end_ts: float | None, natural_min: float | None,
                 dmodel: dict | None, loss_per_h: float, min_ice: float = 0.3,
                 min_saving: float = 0.01) -> dict:
    """steps: plan step dicts (ts, q_set, cop, price, t_out), 15 minutes each. Marks each step's
    'defrost' ('forced' / 'natural' / None) for the chosen schedule and returns the advice. The ice
    now follows from the time since the last defrost × the defrost model's rate (natural_min, a
    predicted next defrost, is only used when given; the integration no longer predicts one: the pipe
    stays flat for most of an interval, so it carries no timing information until the last minutes)."""
    out = {"force_at": None, "saving_eur": 0.0, "natural_at": None, "age_h": None, "ice": None}
    for x in steps:
        x["defrost"] = None
    if not dmodel or not steps or loss_per_h <= 0:
        return out
    first = next((x for x in steps if (x.get("q_set") or 0) > 0), steps[0])
    r0 = rate_per_h(dmodel, first["t_out"], first.get("q_set") or 0.0, first.get("rh")) if (first.get("q_set") or 0) > 0 else 0.0
    if last_end_ts is not None:
        out["age_h"] = round(max(0.0, (now_ts - last_end_ts) / 3600), 2)
    ice0 = None
    if r0 > 0 and natural_min is not None:
        ice0 = min(1.0, max(0.0, 1.0 - (natural_min / 60) * r0))
    elif r0 > 0 and out["age_h"] is not None:
        ice0 = min(1.0, out["age_h"] * r0)
    out["ice"] = None if ice0 is None else round(ice0, 2)
    base, base_marks = _simulate(steps, dmodel, ice0, loss_per_h, None, None)
    first_nat = min((k for k, e in base_marks.items() if e == "natural"), default=len(steps))
    if first_nat < len(steps):
        out["natural_at"] = steps[first_nat]["ts"]
    ices = _ices(steps, dmodel, ice0)
    best, best_k, best_marks = base, None, base_marks
    for every in [min_ice + 0.05 * i for i in range(int((1.0 - min_ice) / 0.05) + 1)]:
        first_k = next((k for k in range(first_nat) if ices[k] is not None and ices[k] >= every), None)
        if first_k is None:
            continue
        for k in range(max(0, first_k - 4), min(first_nat, first_k + 5)):   # up to an hour either way, never after the natural one
            if ices[k] is None or ices[k] < min_ice:
                continue
            c, m = _simulate(steps, dmodel, ice0, loss_per_h, k, every)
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
