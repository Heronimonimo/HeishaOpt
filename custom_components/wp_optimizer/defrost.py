"""Defrost helpers: net heat, the ΔT sensor offset, the defrost state and defrost hours.

During a defrost the cycle runs in reverse and takes heat from the water circuit. The integration
no longer counts defrosts or prices them in the plan: below the frost line their cost and the latent
heat humid air gives the evaporator cancel (measured over three winters), above it there are hardly
any. What remains: the net heat (negative while defrosting), and the defrost hours, which the COP fit
and the start-up profile leave out.
"""
from __future__ import annotations

from dataclasses import dataclass

CP = 4.186 / 60.0          # kW per (L/min · K)


def net_heat_kw(pump_lpm: float | None, outlet: float | None, inlet: float | None,
                offset: float = 0.0) -> float | None:
    """Heat into the water circuit: flow × cp × (outlet − inlet − sensor offset). Negative
    during defrost (outlet below inlet; the pump flow is higher then, which is included)."""
    if pump_lpm is None or outlet is None or inlet is None:
        return None
    return CP * pump_lpm * (outlet - inlet - offset)


@dataclass
class DeltaTOffset:
    """Outlet − inlet reading while the pump circulates with the compressor off (no heat is
    made then): that difference is sensor offset and is subtracted from the net heat.
    Exponential average with a time constant of `tau_h` hours of such operation."""
    offset: float = 0.0
    hours: float = 0.0
    tau_h: float = 6.0
    _last: float | None = None

    def sample(self, ts: float, pump_lpm: float | None, outlet: float | None, inlet: float | None,
               running: bool, defrost: bool) -> None:
        idle = (not running and not defrost and pump_lpm is not None and pump_lpm > 3
                and outlet is not None and inlet is not None and abs(outlet - inlet) < 1.5)
        if idle and self._last is not None:
            dt = max(0.0, min(ts - self._last, 300.0)) / 3600
            # running mean at first, then an exponential average over tau_h hours
            a = dt / (self.hours + dt) if self.hours < self.tau_h else dt / self.tau_h
            self.offset += min(1.0, a) * ((outlet - inlet) - self.offset)
            self.hours += dt
        self._last = ts if idle else None


# ---------------------------------------------------------------- defrost state and hours
def is_defrost_state(state) -> bool:
    return str(state).lower() not in ("off", "inactive", "false", "0", "unknown", "unavailable", "none", "")


def _mostly_running(r: dict, f_run: float = 10.0) -> bool:
    """The compressor ran (most of) the hour. Not "all hour": a defrost stops it twice."""
    f = r.get("f")
    if f is not None:
        return f >= f_run
    return r.get("fmin") is not None and r["fmin"] > 0


def defrost_hours(rows: list[dict], drop_k: float = 3.0) -> set[int]:
    """Hours (ts // 3600) from long-term statistics that contained a defrost: the compressor ran
    most of the hour and the lowest outlet temperature fell well below the mean inlet temperature."""
    out = set()
    for r in rows:
        omin, inl = r.get("flow_min"), r.get("inlet")
        if _mostly_running(r) and omin is not None and inl is not None and omin < inl - drop_k:
            out.add(int(r["ts"]) // 3600)
    return out
