"""Whether the room sensor is good enough to learn the house from and to plan on: its steps and how often it changes,
from the recorder's state history, checked after a start and every night. Too coarse (a whole-degree thermostat jumping
20 ↔ 21 °C looks like a house that stores and loses kilowatts: rube on Tweakers, no fit at all) or too slow (a reading an
hour, skipping values): a repair issue each, gone at the first check that finds the sensor good."""
from __future__ import annotations

import logging
import time as _time
from datetime import datetime, timezone

from ..config import CFG
from ..const import DOMAIN, SRC_ROOM

_LOGGER = logging.getLogger(__name__)
_C = CFG["room_sensor"]
WINDOW_S = _C["window_days"] * 86400
STEP_MAX = _C["step_max_k"]
MIN_CHANGES = _C["min_changes"]
SLOW_S = _C["slow_min"] * 60
SLOW_CHANGES = _C["slow_min_changes"]
SKIP_SHARE = _C["skip_share"]
COARSE, SLOW = "room_sensor_coarse", "room_sensor_slow"      # the repair issues


def _quantile(v: list[float], q: float) -> float:
    s = sorted(v)
    return s[min(len(s) - 1, int(q * len(s)))]


def check(states: list[tuple[float, str]]) -> dict:
    """The room sensor's state history [(ts, state)] → {"verdict": "coarse" | "slow" | "ok" | None, "step": K,
    "minutes": between changes, "changes": n} (pure). None: too few changes to tell. step: a small one of its changes
    (the lowest fifth); minutes: a short one of the times between changes (the lowest tenth). A good sensor in a steady
    room can also be silent for hours, but then moves by its smallest step: slow is one that also skips values."""
    steps, waits, last = [], [], None
    for ts, st in states:
        try:
            v = float(st)
        except (TypeError, ValueError):
            v = float("nan")
        if v != v:                                     # unavailable: the time and the jump over it say nothing
            last = None
            continue
        if last is None:
            last = (None, v)
        elif abs(v - last[1]) > 1e-6:
            steps.append(abs(v - last[1]))
            if last[0] is not None:
                waits.append(ts - last[0])
            last = (ts, v)
    out = {"verdict": None, "changes": len(steps), "step": None, "minutes": None}
    if len(steps) < MIN_CHANGES:
        return out
    step = _quantile(steps, 0.2)
    out.update(verdict="ok", step=float(f"{step:.2f}"))
    if waits:
        out["minutes"] = int(_quantile(waits, 0.1) // 60)
    if step > STEP_MAX + 0.01:
        out["verdict"] = "coarse"
    elif len(waits) >= SLOW_CHANGES and _quantile(waits, 0.1) >= SLOW_S \
            and sum(1 for x in steps if x > 1.5 * min(steps)) >= SKIP_SHARE * len(steps):
        out["verdict"] = "slow"
    return out


async def async_check(coord) -> dict | None:
    """Check the room sensor and set or clear its repair issue; None without one. A notice only: never raises."""
    from .measured_history import fetch_states
    eid = (coord.sources or {}).get(SRC_ROOM)
    if not isinstance(eid, str) or "." not in eid:
        return None
    try:
        now = _time.time()
        got = check(await fetch_states(coord.hass, eid, datetime.fromtimestamp(now - WINDOW_S, timezone.utc),
                                       datetime.fromtimestamp(now, timezone.utc)))
        from homeassistant.helpers import issue_registry as ir
        for issue, verdict in ((COARSE, "coarse"), (SLOW, "slow")):
            if got["verdict"] == verdict:
                ir.async_create_issue(coord.hass, DOMAIN, issue, is_fixable=False, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=issue,
                                      translation_placeholders={"sensor": eid, "step": f"{got['step']:g}",
                                                                "minutes": str(got["minutes"])})
            elif got["verdict"] is not None:           # too few changes to tell: an issue shown stays
                ir.async_delete_issue(coord.hass, DOMAIN, issue)
        return got
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("room sensor check: %s", err)
        return None
