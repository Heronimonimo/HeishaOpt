"""The fixed lengths of time (the recorder's rows, a price slot, the plan's step) and reading a number from text: one
definition each. Pure Python."""
from __future__ import annotations

import math

from ..config import CFG

ROW_S = 300                 # s: the recorder's 5-minute rows
PRICE_SLOT_S = 900          # s: a day-ahead price per quarter hour (every UTC offset is a multiple)
HOUR_S = 3600
DAY_S = 86400
PLAN_STEP_S = int(CFG["internal_settings"]["step_min"] * 60)   # s: the plan's step


def to_float(v) -> float | None:
    """The value as a number; None when it is not one (or not finite)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None
