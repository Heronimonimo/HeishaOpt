"""Load balancing: a live cap on the heat pump's electricity (*Power limit now*, W; 0: none), e.g. set by an
automation from the house's total load. Pure logic; the coordinator applies it to the current plan step
(planning.current_step, and the next step of the early ramp) and feeds it the measured power (live._decide).

The cap is the most heat whose expected electricity fits under the limit: the plan's own model (heat ÷ COP from the
service-manual tables, the low-output gain, the water temperature that heat needs and the outdoor air; the
coordinator passes it in as pel(q)), times a correction k = measured ÷ expected electricity, learned while the heat
pump runs steadily (time constant TRIM_TAU_S, within TRIM_RANGE). In frequency control the lower heat is a lower
wanted frequency. Not below the minimum load while the limit allows the minimum load's electricity: measured while
the heat pump runs steadily at its minimum frequency (PMIN_TAU_S), until then expected. Only a limit below it stops
the heat pump (this overrides *Min on time*: a load limit protects the supply); it starts again as soon as the limit
allows it (and *Min off time* has passed: planning._guard_on_off). No margin: whoever wants one sets the limit lower.
Hot water and defrosts are not steered, so not limited either; the heat pump's own start ramp (~35 Hz for 2-4
minutes) can exceed the limit briefly."""
from __future__ import annotations

import math
from collections.abc import Callable

from .config import CFG

_PL = CFG["power_limit"]
TRIM_TAU_S = _PL["trim_tau_s"]              # s: the correction follows measured / expected with this time constant ...
TRIM_RANGE = tuple(_PL["trim_range"])       # ... within this range
TRIM_MAX_GAP_S = _PL["trim_max_gap_s"]      # s: a longer gap between samples restarts the clocks
PMIN_TAU_S = _PL["pmin_tau_s"]              # s: the minimum load's electricity, smoothed with this time constant
BISECT_N = 14                               # bisection steps for the cap (heat to within ~0.001 of its range)


class PowerLimiter:
    def __init__(self) -> None:
        self.k = 1.0                         # measured ÷ expected electricity (the model's correction)
        self.off = False                     # off because of the limit
        self.pmin_kw: float | None = None    # electricity at minimum load (measured, steady at the minimum frequency)
        self._ts: float | None = None
        self._pmin_ts: float | None = None

    def learn_pmin(self, now: float, elec_kw: float | None, at_min: bool) -> None:
        """The minimum load's electricity from the measured power while the heat pump runs steadily at its minimum
        frequency (no defrost, no hot water, past its start ramp)."""
        if not at_min or elec_kw is None or elec_kw <= 0.05:
            self._pmin_ts = None
            return
        if self.pmin_kw is None:
            self.pmin_kw, self._pmin_ts = elec_kw, now
            return
        dt = now - self._pmin_ts if self._pmin_ts is not None else 0.0
        self._pmin_ts = now
        if 0 < dt <= TRIM_MAX_GAP_S:
            self.pmin_kw += (1.0 - math.exp(-dt / PMIN_TAU_S)) * (elec_kw - self.pmin_kw)

    def apply(self, step: dict | None, limit_w: float, qmin: float, pel: Callable[[float], float | None]) -> dict | None:
        """The step within the limit: unchanged, with less heat ('power_cap': the heat it was capped to; at least the
        minimum load while its electricity fits), or off when not even that fits. pel(q): the expected electricity
        (kW) at heat q in this step, None where the heat cannot be delivered."""
        if step is None or not limit_w or limit_w <= 0:
            self.off = False
            return step
        q = step.get("q_set") or 0.0
        if q <= 0:
            return step
        lim = limit_w / 1000.0

        def exp_kw(x: float) -> float:
            v = pel(x)
            return math.inf if v is None else v * self.k

        pmin = self.pmin_kw if self.pmin_kw is not None else exp_kw(qmin)
        if lim < pmin:
            self.off = True
            return {**step, "q_set": 0.0, "mode": "off", "flow": None, "power_cap": 0.0,
                    "guard": f"power limit {limit_w:.0f} W: below the minimum load's {pmin * 1000:.0f} W, off"}
        self.off = False
        if q <= qmin + 1e-6 or exp_kw(q) <= lim:
            return step
        lo, hi = qmin, q                             # exp_kw(lo) fits (or lo is the minimum load), exp_kw(hi) does not
        for _ in range(BISECT_N):
            mid = 0.5 * (lo + hi)
            if exp_kw(mid) <= lim:
                lo = mid
            else:
                hi = mid
        cap = lo
        low = cap <= qmin + 1e-6
        return {**step, "q_set": round(cap, 2), "power_cap": round(cap, 2), **({"mode": "low"} if low else {}),
                "guard": (f"power limit {limit_w:.0f} W: minimum load ({pmin * 1000:.0f} W) instead of {q:.1f} kW" if low
                          else f"power limit {limit_w:.0f} W: {cap:.1f} kW heat (expected {exp_kw(cap) * 1000:.0f} W) "
                               f"instead of {q:.1f} kW")}

    def sample(self, now: float, elec_kw: float | None, expected_kw: float | None, steady: bool) -> None:
        """Learn the correction measured ÷ expected while the heat pump runs steadily (expected: the model's
        electricity for the heat it gives now)."""
        if not steady or elec_kw is None or elec_kw <= 0.05 or expected_kw is None or expected_kw <= 0.1:
            self._ts = None
            return
        if self._ts is None or now - self._ts > TRIM_MAX_GAP_S or now <= self._ts:
            self._ts = now
            return
        a = 1.0 - math.exp(-(now - self._ts) / TRIM_TAU_S)
        r = max(TRIM_RANGE[0], min(TRIM_RANGE[1], elec_kw / expected_kw))
        self.k = max(TRIM_RANGE[0], min(TRIM_RANGE[1], self.k + a * (r - self.k)))
        self._ts = now
