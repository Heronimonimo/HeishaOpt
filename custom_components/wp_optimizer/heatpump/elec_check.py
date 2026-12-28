"""The electricity sensor against the compressor: a sensor that reads (about) 0 W while the compressor runs.

HeishaMon's own consumption (Heat_Power_Consumption, TOP15) is Panasonic's estimate in 200 W steps; at low load it
reads 0 W while the unit takes 150-300 W (an S0 meter beside it, Tweakers 18 Dec 2026; issue #18: the model 40 % above
the measured electricity). With that sensor the COP, the costs and the Model report are wrong. This counts, over the
last WINDOW_S, the running minutes (compressor on, no defrost, not heating the tank: Heat_Power_Consumption leaves the
hot water out, #91) and how many of them read below ZERO_KW; the panel
shows a banner when at least MIN_RUN_S ran and at least ZERO_SHARE of it read 0.
"""
from __future__ import annotations

from collections import deque

from ..config import CFG
from ..models.rounding import rnd

_C = CFG["elec_check"]
WINDOW_S = _C["window_h"] * 3600   # s: the window looked at
MIN_RUN_S = _C["min_run_s"]  # s: at least this much running in the window before judging
ZERO_SHARE = _C["zero_share"]   # the share of the running time at 0 that raises the banner
ZERO_KW = _C["zero_kw"]      # kW: below this counts as 0 (20 W: the 0 step of a 200 W-step estimate)
MAX_DT_S = _C["max_dt_s"]    # s: a longer gap between samples counts as this (a restart, a sensor gap)


class ElecCheck:
    """Samples of (time, running seconds, of them at 0 W); flagged() over the last WINDOW_S."""

    def __init__(self) -> None:
        self._rows: deque[tuple[float, float, float]] = deque()
        self._last: float | None = None

    def sample(self, now: float, running: bool, elec_kw: float | None) -> None:
        """One live update: running = compressor on, no defrost, no hot water; elec_kw None (unknown) is not counted."""
        last, self._last = self._last, now
        if last is None or now <= last:
            return
        dt = min(now - last, MAX_DT_S)
        if running and elec_kw is not None:
            self._rows.append((now, dt, dt if elec_kw < ZERO_KW else 0.0))
        while self._rows and self._rows[0][0] < now - WINDOW_S:
            self._rows.popleft()

    def summary(self, now: float) -> dict:
        """{running_min, zero_min, share, flagged} over the last WINDOW_S."""
        rows = [r for r in self._rows if r[0] >= now - WINDOW_S]
        run = sum(r[1] for r in rows)
        zero = sum(r[2] for r in rows)
        share = zero / run if run > 0 else None
        return {"running_min": round(run / 60), "zero_min": round(zero / 60),
                "share": rnd(share, "ratio"),
                "flagged": run >= MIN_RUN_S and share is not None and share >= ZERO_SHARE}
