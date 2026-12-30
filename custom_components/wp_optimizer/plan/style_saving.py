"""What each comfort style saves in this house (the panel, Settings → Comfort): once a day the plan is also worked out
for every style and for a house held exactly at its target (tuning.yaml comfort_firm), with the same prices and weather.
A plan that ends with a cooler house pays for that heat. The saving is over the days together, so one odd day counts
little. Space heating only: hot water costs the same with every style."""
from __future__ import annotations

from dataclasses import replace
import logging

from ..config import CFG
from ..models.energy_balance import mass_capacity
from ..models.house_model import mass_step
from ..models.rounding import rnd
from .comfort import FIRM, RANGES, normal_weight
from .step_limits import with_heat_value, with_limits

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
_P = CFG["plan"]
WEIGHTS = {**{style: normal_weight(k) for style, k in RANGES.items()}, "exact": FIRM}
KEEP_DAYS = _P["style_days"]
FROM_HOUR = _P["style_from_hour"]            # tomorrow's prices are known by then


def heat_left(p, plan, mass: float | None, dt_h: float) -> float:
    """kWh in the house at the plan's end, above 0 °C: only differences between plans mean something."""
    held = p.thermal_mass * plan.steps[-1]["t_room"]
    if mass is not None and p.mass_coupling:
        for row in plan.steps:
            mass = mass_step(mass, row["t_room"] - row.get("drop", 0.0), dt_h)
        held += mass_capacity(p) * mass
    return held


class StyleSaving:
    def __init__(self) -> None:
        self.days: list[dict] = []           # {"day": ISO date, "exact": €, "comfort": €, "balanced": €, "flexible": €}

    def due(self, now) -> bool:
        """now: local time. Once a day after FROM_HOUR, and at once when there is nothing yet."""
        return not self.days or (now.hour >= FROM_HOUR and self.days[-1]["day"] != now.date().isoformat())

    def work_out(self, run, now, p, s, steps: list, start: float, on0: bool, mass: float | None) -> list:
        """run: PlanProcess.run. In the executor. A style without a plan: nothing for today. The steps of the plan
        held at its target (ComfortKeeper.firmest)."""
        worth = with_heat_value(p, s, with_limits(p, s, steps))[-1].heat_eur
        day, held, firm = {"day": now.date().isoformat()}, None, []
        for style, weight in WEIGHTS.items():
            plan = run(p, replace(s, comfort_weight=float(weight)), steps, start, on0, mass)
            if not plan.ok or not plan.steps:
                _LOGGER.debug("No saving per comfort style today: %s", plan.message)
                return firm
            firm = plan.steps if style == "exact" else firm
            left = heat_left(p, plan, mass, steps[0].dt_h)
            held = left if held is None else held
            day[style] = rnd(plan.cost + worth * (held - left), "money")
        self.days = [*(d for d in self.days if d["day"] != day["day"]), day][-KEEP_DAYS:]
        return firm

    def info(self) -> dict | None:
        """{"saving": {style: share of the cost at exactly the target}, "days"}; None: nothing yet, or hardly any
        heating."""
        exact = sum(d["exact"] for d in self.days)
        if exact < _P["style_least_eur"] * max(1, len(self.days)):
            return None
        return {"days": len(self.days),
                "saving": {style: rnd(1 - sum(d[style] for d in self.days) / exact, "ratio")
                           for style in RANGES}}

    def to_list(self) -> list[dict]:
        return self.days

    def load(self, stored) -> None:
        keys = {"day", *WEIGHTS}
        self.days = [d for d in stored or [] if isinstance(d, dict) and keys <= set(d)][-KEEP_DAYS:]
