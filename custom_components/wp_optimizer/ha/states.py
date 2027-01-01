"""Small helpers of the coordinator's parts: reading Home Assistant states."""
from __future__ import annotations

import math

from homeassistant.core import HomeAssistant

from ..config import CFG
from ..heatpump.steering import RUNNING_HZ   # the compressor runs above this frequency

_LIVE = CFG["live"]
RUNNING_HEAT_KW = _LIVE["running_heat_kw"]  # ... or, without a frequency, above this heat output

UNKNOWN_STATES = ("unknown", "unavailable", "none", "")


def _is_unknown(st) -> bool:
    """No state, or one of HA's 'no value' states."""
    return st is None or str(st.state).lower() in UNKNOWN_STATES


def from_before(state, entry) -> bool:
    """This stored state is from before the config entry: Home Assistant keeps it for a week after HeishaOpt's removal."""
    made, seen = getattr(entry, "created_at", None), getattr(state, "last_updated", None)
    return made is not None and seen is not None and seen < made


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


def stored_state(hass, entity_id: str | None):
    """The state an entity had before the restart (Home Assistant's restore data), or None. Since HA 2024 the data
    has async_get_stored_state(); the dict last_states of older versions is gone (on 2026.11 reading it raised an
    AttributeError, which silently skipped the one-time conversions that read it)."""
    if not entity_id:
        return None
    from homeassistant.helpers.restore_state import async_get as restore_data
    try:
        data = restore_data(hass)
    except Exception:  # noqa: BLE001 - no restore data (a new install)
        return None
    if hasattr(data, "async_get_stored_state"):
        st = data.async_get_stored_state(entity_id)
    else:
        st = getattr(data, "last_states", {}).get(entity_id)
    return st.state if st is not None else None


def iso_time(ts: float | None) -> str | None:
    """A time stamp (Unix seconds) as every attribute shows it: ISO 8601 in UTC, to the second; None stays None."""
    if ts is None:
        return None
    from homeassistant.util import dt as dt_util
    return dt_util.utc_from_timestamp(float(ts)).isoformat(timespec="seconds")

