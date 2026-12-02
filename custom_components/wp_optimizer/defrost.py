"""Defrost helpers: net heat, the ΔT sensor offset, the defrost state and defrost hours.

During a defrost the cycle runs in reverse and takes heat from the water circuit. The integration
no longer counts defrosts or prices them in the plan: when the coil ices up, their cost and the latent
heat humid air gives the evaporator cancel (measured over three winters), above it there are hardly
any. What remains: the net heat (negative while defrosting), the defrost hours, which the COP fit
and the start-up profile leave out, and the service manual's deice rule.

Deice rule (WH-MDC05/07/09J3E5 service manual, 15.2.2 "Deice judging condition", read from the graph):
a defrost starts when the heat pump has been heating for more than 35 minutes and the outdoor pipe
temperature has been below this line for 3 minutes:

    line(T_out) = clamp(−10 + 0.8 · T_out, −26, −6)      (−26 below −20 °C, −6 above +5 °C)

The heat pump judges it at its own outdoor reading. With the alternative outdoor sensor that reading is
lowered (about 4–5 K), so the heat pump's own defrost comes late and the coil ices up; the coordinator
evaluates the rule at the real outdoor temperature and, with *Steer defrosts*, forces the defrost.
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import CFG

CP = 4.186 / 60.0          # kW per (L/min · K)
DEICE_HEAT_MIN = 35.0      # minutes of heating before a defrost may start (manual)
DEICE_BELOW_MIN = 3.0      # minutes the outdoor pipe must stay below the line (manual)
_D = CFG["defrost"]
OFFSET_MIN_H = _D["offset_min_h"]          # h: the ΔT offset is applied once learned this long
IDLE_MIN_FLOW = _D["idle_min_flow_lpm"]    # L/min: idle circulation above this pump flow ...
IDLE_MAX_DT = _D["idle_max_dt_k"]          # K: ... with outlet − inlet within this
OFFSET_MAX_DT_S = _D["offset_max_dt_s"]    # s: at most this long counts between two samples


def deice_line(t_out: float) -> float:
    """Manual defrost line: outdoor pipe below this (for 3 min, after 35 min heating) → defrost."""
    return max(-26.0, min(-6.0, -10.0 + 0.8 * t_out))


class DeiceRule:
    """The service manual's deice rule (deice_line), evaluated with the REAL outdoor temperature: after more than
    35 min of heating, a defrost once the outdoor pipe has been below the line for 3 min. With a lowered
    (alternative) outdoor reading the heat pump's own rule comes too late; this says when."""

    def __init__(self) -> None:
        self.below_since: float | None = None       # outdoor pipe below the deice line since

    def update(self, now: float, running: bool, dfr: bool, pipe: float | None, t_real: float | None,
               start_ts: float | None, defrost_end: float | None) -> dict:
        """The rule's state now (the coordinator's defrost_rule). start_ts: the compressor's last start,
        defrost_end: the end of the last defrost (the heating clock restarts at the later one)."""
        lim = deice_line(t_real) if t_real is not None else None
        if running and not dfr and pipe is not None and lim is not None and pipe < lim:
            if self.below_since is None:
                self.below_since = now
        else:
            self.below_since = None
        starts = [x for x in (start_ts, defrost_end) if x is not None]
        heating_min = (now - max(starts)) / 60 if running and starts else 0.0
        below_min = (now - self.below_since) / 60 if self.below_since else 0.0
        return {"pipe": pipe, "line_real": None if lim is None else round(lim, 1), "real_outdoor": t_real,
                "below_line_min": round(below_min, 1), "heating_min": round(heating_min, 1),
                "due": bool(running and not dfr and heating_min > DEICE_HEAT_MIN and below_min >= DEICE_BELOW_MIN),
                "defrosting": bool(dfr)}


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
    tau_h: float = _D["offset_tau_h"]
    _last: float | None = None

    def sample(self, ts: float, pump_lpm: float | None, outlet: float | None, inlet: float | None,
               running: bool, defrost: bool) -> None:
        idle = (not running and not defrost and pump_lpm is not None and pump_lpm > IDLE_MIN_FLOW
                and outlet is not None and inlet is not None and abs(outlet - inlet) < IDLE_MAX_DT)
        if idle and self._last is not None:
            dt = max(0.0, min(ts - self._last, OFFSET_MAX_DT_S)) / 3600
            # running mean at first, then an exponential average over tau_h hours
            a = dt / (self.hours + dt) if self.hours < self.tau_h else dt / self.tau_h
            self.offset += min(1.0, a) * ((outlet - inlet) - self.offset)
            self.hours += dt
        self._last = ts if idle else None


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
