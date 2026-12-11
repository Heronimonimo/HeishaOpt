"""The unit model's two calls, for whichever model a parameter set belongs to (ADR-0008): the Simple model
(simple_model.py, '_kind': 'simple', the Models in hardware/simple_model.yaml) or the fitted Cycle model
(cycle_model.py, every other Model). Same signatures as cycle_model.heating / hz_for_heat."""
from __future__ import annotations

from . import cycle_model as RF
from . import simple_model as SM

CW = RF.CW


def _m(p: dict):
    return SM if p.get("_kind") == "simple" else RF


def heating(p: dict, hz: float, t_ret: float, lpm: float, t_air: float, rh: float | None = None, *args, **kw):
    return _m(p).heating(p, hz, t_ret, lpm, t_air, rh, *args, **kw)


def hz_for_heat(p: dict, q: float, t_ret: float, lpm: float, t_air: float, rh: float | None = None, *args, **kw):
    return _m(p).hz_for_heat(p, q, t_ret, lpm, t_air, rh, *args, **kw)


def power_limit_kw(p: dict) -> float | None:
    """kW: the electricity the unit's current limit allows (outdoor unit, no pump), or None (the Cycle model: none)."""
    return p.get("_p_limit_kw")
