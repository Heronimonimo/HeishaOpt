"""Defrost helpers: heat power, the ΔT sensor offset, the defrost state and defrost hours.

During a defrost the cycle runs in reverse and takes heat from the water circuit. The integration
no longer counts defrosts or prices them in the plan: when the coil ices up, their cost and the latent
heat humid air gives the evaporator cancel (measured over three winters), above it there are hardly
any; the fitted model has the defrosts in on average. What remains: the heat power (negative while defrosting) and the
defrost hours, which the fits leave out.

The service manual's deice condition is in the Series files of the model build
(tools/modelbuild/hw/hardware/series/*.yaml, deice) and reaches the integration through the catalogue: the Defrost guard
(HeishaOpt's HeishaMon rules) forces a defrost with it at the real outdoor temperature while the alternative outdoor
sensor lowers the heat pump's own reading. The integration itself does not steer defrosts (removed in 0.29); a forced
defrost is a defrost like any other here."""
from __future__ import annotations

from dataclasses import dataclass

from ..config import CFG
from .unit_view import cw                    # the heating liquid: kW per (l/min · K)

_D = CFG["defrost"]
OFFSET_MIN_H = _D["offset_min_h"]          # h: the ΔT offset is applied once learned this long
IDLE_MIN_FLOW = CFG["flow_zero"]["max_lpm"]    # L/min: idle circulation above this pump flow ...
IDLE_MAX_DT = _D["idle_max_dt_k"]          # K: ... with outlet − inlet within this
IDLE_SETTLE_S = _D["idle_settle_s"]        # s: ... and going on this long already
OFFSET_MAX_DT_S = _D["offset_max_dt_s"]    # s: at most this long counts between two samples


def heat_power_kw(pump_lpm: float | None, outlet: float | None, inlet: float | None,
                offset: float = 0.0) -> float | None:
    """Heat into the water circuit: flow × cp × (outlet − inlet − sensor offset). Negative
    during defrost (outlet below inlet; the pump flow is higher then, which is included)."""
    if pump_lpm is None or outlet is None or inlet is None:
        return None
    return cw() * pump_lpm * (outlet - inlet - offset)


@dataclass
class DeltaTOffset:
    """Outlet − inlet reading while the pump circulates with the compressor off (no heat is
    made then): that difference is sensor offset and is subtracted from the heat power.
    Exponential average with a time constant of `tau_h` hours of such operation. The flow alone does not say that
    the pump circulates: HeishaMon can keep the last flow after a stop (#124: 15.89 l/min for 1.5 h at pump speed 0),
    and in standing water the two sensors cool each at their own rate."""
    offset: float = 0.0
    hours: float = 0.0
    tau_h: float = _D["offset_tau_h"]
    _last: float | None = None
    _since: float | None = None             # circulating without the compressor since

    def sample(self, ts: float, pump_lpm: float | None, outlet: float | None, inlet: float | None,
               running: bool, defrost: bool, pump_rpm: float | None = None) -> None:
        """pump_rpm: the pump speed; None (no such sensor): the flow alone decides."""
        idle = (not running and not defrost and pump_lpm is not None and pump_lpm > IDLE_MIN_FLOW
                and (pump_rpm is None or pump_rpm >= 1)
                and outlet is not None and inlet is not None and abs(outlet - inlet) < IDLE_MAX_DT)
        if not idle:
            self._last = self._since = None
            return
        if self._since is None:
            self._since = ts
        if self._last is not None and ts - self._since > IDLE_SETTLE_S:
            dt = max(0.0, min(ts - self._last, OFFSET_MAX_DT_S)) / 3600
            # running mean at first, then an exponential average over tau_h hours
            a = dt / (self.hours + dt) if self.hours < self.tau_h else dt / self.tau_h
            self.offset += min(1.0, a) * ((outlet - inlet) - self.offset)
            self.hours += dt
        self._last = ts


# ---------------------------------------------------------------- defrost state and hours
def _mostly_running(r: dict, f_run: float = _D["run_hz"]) -> bool:
    """The compressor ran (most of) the hour. Not "all hour": a defrost stops it twice."""
    f = r.get("f")
    if f is not None:
        return f >= f_run
    return r.get("fmin") is not None and r["fmin"] > 0


def defrost_hours(rows: list[dict], drop_k: float = _D["drop_k"]) -> set[int]:
    """Hours (ts // 3600) from long-term statistics that contained a defrost: the compressor ran
    most of the hour and the lowest outlet temperature fell well below the mean inlet temperature."""
    out = set()
    for r in rows:
        omin, inl = r.get("flow_min"), r.get("inlet")
        if _mostly_running(r) and omin is not None and inl is not None and omin < inl - drop_k:
            out.add(int(r["ts"]) // 3600)
    return out
