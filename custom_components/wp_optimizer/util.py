"""Small helpers of the coordinator's parts: reading Home Assistant states."""
from __future__ import annotations

import math

from homeassistant.core import HomeAssistant

from .config import CFG

_LIVE = CFG["live"]
RUNNING_HZ = _LIVE["running_hz"]            # the compressor runs above this frequency ...
RUNNING_HEAT_KW = _LIVE["running_heat_kw"]  # ... or, without a frequency, above this heat output

UNKNOWN_STATES = ("unknown", "unavailable", "none", "")


def _is_unknown(st) -> bool:
    """No state, or one of HA's 'no value' states."""
    return st is None or str(st.state).lower() in UNKNOWN_STATES


def _running(freq: float | None, heat: float | None) -> bool:
    """The compressor runs: by its frequency, else (without one) by HeishaMon's heat output. That heat is
    positive also in the reversed run of a defrost, when the compressor does run; the calculated heat is
    negative then."""
    if freq is not None:
        return freq > RUNNING_HZ
    return heat is not None and heat > RUNNING_HEAT_KW


def _float(hass: HomeAssistant, eid: str | None) -> float | None:
    st = hass.states.get(eid) if eid else None
    try:
        v = float(st.state)
    except (AttributeError, TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None
