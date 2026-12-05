"""Load balancing: a live cap on the heat pump's electricity (*Power limit now*, W; 0: none), e.g. set by an
automation from the house's total load. Pure logic; the coordinator applies it to the current plan step
(planning.current_step) and feeds it the measured power (live._decide).

The step's heat is capped at limit × COP × k: COP the lower of the measured COP now and the step's planned COP (at
a lower output the COP rises, so the estimate errs on the safe side), k a trim learned from the measured power
while capped (towards limit / measured, time constant TRIM_TAU_S, within TRIM_RANGE), so the cap converges on the
limit instead of on the estimate. In frequency control the lower heat is a lower wanted frequency, in water
control a lower planned flow. When even the minimum load does not fit, the step is off: the heat pump stops
(this overrides *Min on time*: a load limit protects the supply) and starts again only once the limit allows the
minimum load + RESUME_MARGIN (and *Min off time* has passed: planning._guard_on_off). Hot water and defrosts are
not steered, so not limited either; the heat pump's own start ramp (~35 Hz for 2-4 minutes) can exceed the limit
briefly."""
from __future__ import annotations

import math

from .config import CFG

_PL = CFG["power_limit"]
TRIM_TAU_S = _PL["trim_tau_s"]              # s: the trim follows limit / measured with this time constant ...
TRIM_RANGE = tuple(_PL["trim_range"])       # ... within this range
TRIM_MAX_GAP_S = _PL["trim_max_gap_s"]      # s: a longer gap between samples restarts the trim's clock
RESUME_MARGIN = _PL["resume_margin"]        # after an off for the limit: on again from minimum load × (1 + this)
COP_RANGE = tuple(_PL["cop_range"])         # a COP outside this is not used for the cap
COP_FALLBACK = _PL["cop_fallback"]          # COP when neither the measured nor the planned one is usable


class PowerLimiter:
    def __init__(self) -> None:
        self.k = 1.0                         # trim on the estimate (limit × COP)
        self.off = False                     # off because of the limit (hysteresis for the restart)
        self._ts: float | None = None

    def cop(self, measured: float | None, planned: float | None) -> float:
        ok = [c for c in (measured, planned) if c is not None and COP_RANGE[0] <= c <= COP_RANGE[1]]
        return min(ok) if ok else COP_FALLBACK

    def cap_kw(self, limit_w: float, cop: float) -> float:
        """The most heat (kW) within the limit."""
        return max(0.0, limit_w / 1000.0 * cop * self.k)

    def apply(self, step: dict | None, limit_w: float, cop_measured: float | None, qmin: float) -> dict | None:
        """The step within the limit: unchanged, with less heat ('power_cap': the heat it was capped to) or off."""
        if step is None or not limit_w or limit_w <= 0:
            self.off = False
            return step
        q = step.get("q_set") or 0.0
        cop = self.cop(cop_measured, step.get("cop"))
        cap = self.cap_kw(limit_w, cop)
        need = qmin * (1.0 + RESUME_MARGIN) if self.off else qmin
        if q <= 0:
            return step
        if cap < need:
            self.off = True
            return {**step, "q_set": 0.0, "mode": "off", "flow": None, "power_cap": 0.0,
                    "guard": f"power limit {limit_w:.0f} W: the minimum load needs about {qmin / cop * 1000:.0f} W, off"}
        self.off = False
        if cap >= q:
            return step
        return {**step, "q_set": round(cap, 2), "power_cap": round(cap, 2),
                "guard": f"power limit {limit_w:.0f} W: {cap:.1f} kW heat instead of {q:.1f} kW"}

    def sample(self, now: float, elec_kw: float | None, limit_w: float, capped: bool, steady: bool) -> None:
        """Learn the trim from the measured power while the cap is in force and the heat pump runs steadily;
        back to 1 when no cap applies."""
        if not limit_w or limit_w <= 0 or not capped:
            self.k, self._ts = 1.0, None
            return
        if not steady or elec_kw is None or elec_kw <= 0.05:
            self._ts = None
            return
        if self._ts is None or now - self._ts > TRIM_MAX_GAP_S or now <= self._ts:
            self._ts = now
            return
        a = 1.0 - math.exp(-(now - self._ts) / TRIM_TAU_S)
        r = max(0.5, min(1.5, limit_w / 1000.0 / elec_kw))
        self.k = max(TRIM_RANGE[0], min(TRIM_RANGE[1], self.k * r ** a))
        self._ts = now
