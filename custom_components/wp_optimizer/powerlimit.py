"""Load balancing: a live cap on the heat pump's electricity (*Power limit now*, W; 0: none), e.g. set by an
automation from the house's total load. Pure logic. It is a frequency limit under the current conditions, applied
where the heat pump's own frequency limit (from its outdoor reading) is (live._decide): the highest frequency whose
expected electricity fits under the limit, aimed the controller's dead band below it (it only steers down once the
frequency is more than the band above what it wants: so it settles at the limit at most). Expected: the plan's own model, the heat at that frequency (the fitted
heat per Hz) ÷ COP (the service-manual tables with the low-output gain, at the water temperature that heat needs and
the outdoor air), times a correction k = measured ÷ expected at the frequency it runs, learned while it runs steadily
(time constant TRIM_TAU_S, within TRIM_RANGE). The plan and its steps are not touched: the limit is about now.
Below the minimum load's electricity (measured while it runs steadily at its minimum frequency, PMIN_TAU_S; until
then expected) the step is off: the heat pump stops (this overrides *Min on time*: a load limit protects the
supply) and starts again as soon as the limit allows it (and *Min off time* has passed: planning._guard_on_off).
No margin: whoever wants one sets the limit lower. Hot water and defrosts are not steered, so not limited either;
the heat pump's own start ramp (~35 Hz for 2-4 minutes) can exceed the limit briefly."""
from __future__ import annotations

import math
from collections.abc import Callable

from .config import CFG

_PL = CFG["power_limit"]
TRIM_TAU_S = _PL["trim_tau_s"]              # s: the correction follows measured / expected with this time constant ...
TRIM_RANGE = tuple(_PL["trim_range"])       # ... within this range
TRIM_MAX_GAP_S = _PL["trim_max_gap_s"]      # s: a longer gap between samples restarts the clocks
PMIN_TAU_S = _PL["pmin_tau_s"]              # s: the minimum load's electricity, smoothed with this time constant
BISECT_N = 14                               # bisection steps for the frequency limit (to ~0.01 Hz)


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

    def apply(self, step: dict | None, limit_w: float, pmin_expected_kw: float | None) -> dict | None:
        """The step, or off when the limit is below the minimum load's electricity (measured, else expected)."""
        if step is None or not limit_w or limit_w <= 0:
            self.off = False
            return step
        if (step.get("q_set") or 0.0) <= 0:
            return step
        pmin = self.pmin_kw if self.pmin_kw is not None else pmin_expected_kw
        if pmin is not None and limit_w / 1000.0 < pmin:
            self.off = True
            return {**step, "q_set": 0.0, "mode": "off", "flow": None, "power_cap": 0.0,
                    "guard": f"power limit {limit_w:.0f} W: below the minimum load's {pmin * 1000:.0f} W, off"}
        self.off = False
        return step

    def hz_limit(self, limit_w: float, hz_lo: float, hz_hi: float, elec_of_hz: Callable[[float], float | None]) -> float | None:
        """The highest frequency in [hz_lo, hz_hi] whose expected electricity (× the correction) fits under the limit;
        hz_lo when none does (the step is then off by apply, or the measured minimum fits), None when all of it fits."""
        if not limit_w or limit_w <= 0 or hz_hi <= hz_lo:
            return None
        lim = limit_w / 1000.0

        def exp_kw(hz: float) -> float:
            v = elec_of_hz(hz)
            return math.inf if v is None else v * self.k

        if exp_kw(hz_hi) <= lim:
            return None
        lo, hi = hz_lo, hz_hi
        for _ in range(BISECT_N):
            mid = 0.5 * (lo + hi)
            if exp_kw(mid) <= lim:
                lo = mid
            else:
                hi = mid
        return lo

    def sample(self, now: float, elec_kw: float | None, expected_kw: float | None, steady: bool) -> None:
        """Learn the correction measured ÷ expected while the heat pump runs steadily (expected: the model's
        electricity at the frequency it runs now)."""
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
