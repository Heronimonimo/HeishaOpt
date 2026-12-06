"""The heat pump's own circulation pump: measured (calibration) and steered (pump duty per plan step).

HeishaMon's *Max pump duty* (SET15) is the speed command of the pump. Measured on a WH-MDC05J3E5 (3 Dec 2026,
compressor off): the speed follows the duty in a straight line above a floor (duty 80 = 1400 rpm there; lower
values are accepted and do nothing), the flow is proportional to the speed (a closed loop: resistance ∝ flow²),
and the electricity follows the speed cubed (the affinity laws), plus a few watts for the pump's electronics:

    rpm   = max(floor, a + b·duty)
    flow  = c·rpm + f0                       (l/min)
    pump  = p0 + p3·(rpm / 2000)³            (W)

The calibration measures these on each heat pump during a planned off block (the compressor off, so the
electricity meter shows the pump alone): a series of duties around the user's own, a few minutes each, then the
user's duty again.

The cost of a lower flow is a warmer outlet: for the same heat q the radiators need the same mean water
temperature, so the outlet rises by half the extra ΔT (ΔT = q / (flow·c_water)), and the compressor uses
W/K more per degree (from the COP table). The best duty minimises pump + that penalty; it keeps the ΔT at about
3.1-3.5 K on the measured machine at every load. Without a usable power curve (no electricity meter with watt
resolution) the duty is chosen for a fixed ΔT instead. While the compressor is off (planned off steps) only the
pump counts: the lowest duty that still moves the speed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from .config import CFG

_P = CFG["pump"]
CAL_STEP = _P["cal_step"]              # duty step of the calibration
CAL_BELOW = _P["cal_below"]            # from this far below the user's duty ...
CAL_ABOVE = _P["cal_above"]            # ... to this far above it
CAL_WIDE_ABOVE = _P["cal_wide_above"]  # in test mode: to this far above it, in steps twice as large
CAL_GAP_S = _P["cal_gap_s"]            # a missing reading for longer than this stops the calibration
CAL_SETTLE_S = _P["cal_settle_s"]      # per duty: wait this long (the pump ramps; an S0 meter lags 1-2 min) ...
CAL_MEASURE_S = _P["cal_measure_s"]    # ... then average this long
CAL_MARGIN_S = _P["cal_margin_s"]      # the plan must stay off this much longer than the calibration takes
FLOOR_RPM = _P["floor_rpm"]            # rpm: points within this of the lowest speed are at the floor
POWER_MIN_SPAN_W = _P["power_min_span_w"]  # the power curve is used when the pump's watts span at least this ...
POWER_MAX_RMS_W = _P["power_max_rms_w"]    # ... and the cubic fits within this (else: a fixed ΔT instead)
DUTY_BAND = _P["duty_band"]            # a running duty is changed only when the best one is this far off ...
WATER_KJ_PER_L_K = 4.186
RPM_REF = 2000.0


def delta_t(q_kw: float, flow_lpm: float) -> float:
    """ΔT over the radiators (K) for heat q at a flow."""
    return q_kw / (flow_lpm / 60.0 * WATER_KJ_PER_L_K)


def _lin(x: list[float], y: list[float]) -> tuple[float, float]:
    """Least squares y = a + b·x."""
    mx, my = sum(x) / len(x), sum(y) / len(y)
    sxx = sum((v - mx) ** 2 for v in x)
    if sxx <= 0:
        raise ValueError("no spread")
    b = sum((u - mx) * (v - my) for u, v in zip(x, y)) / sxx
    return my - b * mx, b


@dataclass
class PumpCurve:
    floor_duty: int
    floor_rpm: float
    rpm_a: float
    rpm_b: float
    flow_c: float
    flow_f0: float
    duty_max: int                  # highest calibrated duty (no extrapolation above it)
    p0: float | None = None        # W; None: no usable power curve (then a fixed ΔT is used)
    p3: float | None = None
    rms_w: float | None = None
    ts: float = 0.0
    points: list = field(default_factory=list)   # [(duty, rpm, flow, watts|None)] as measured

    def rpm(self, duty: float) -> float:
        if duty <= self.floor_duty:
            return self.floor_rpm                      # measured: at and below the floor duty the speed is the floor
        return max(self.floor_rpm, self.rpm_a + self.rpm_b * duty)

    def flow(self, duty: float) -> float:
        return self.flow_c * self.rpm(duty) + self.flow_f0

    def watts(self, duty: float) -> float | None:
        if self.p0 is None:
            return None
        return self.p0 + self.p3 * (self.rpm(duty) / RPM_REF) ** 3

    def duties(self) -> range:
        return range(self.floor_duty, self.duty_max + 1)

    @classmethod
    def fit(cls, points: list[tuple], ts: float = 0.0) -> "PumpCurve | None":
        """From calibration points [(duty, rpm, flow, watts|None)]; None when they do not show a pump curve."""
        pts = sorted(p for p in points if p[1] is not None and p[2] is not None)
        if len(pts) < 4:
            return None
        lo = min(p[1] for p in pts)
        floor = [p for p in pts if p[1] - lo <= FLOOR_RPM]
        above = [p for p in pts if p[1] - lo > FLOOR_RPM]
        if len(above) < 3:
            return None
        floor_duty = max(p[0] for p in floor)          # the highest duty still at the floor (the lowest one is that)
        try:
            ra, rb = _lin([p[0] for p in above], [p[1] for p in above])
            fa, fb = _lin([p[1] for p in pts], [p[2] for p in pts])
        except ValueError:
            return None
        if rb <= 0 or fb <= 0:
            return None
        floor_rpm = sum(p[1] for p in floor) / len(floor)
        cur = cls(floor_duty=int(floor_duty), floor_rpm=floor_rpm, rpm_a=ra, rpm_b=rb, flow_c=fb, flow_f0=fa,
                  duty_max=int(max(p[0] for p in pts)), ts=ts, points=[list(p) for p in pts])
        wp = [p for p in pts if p[3] is not None]
        if len(wp) >= 4:
            x = [(p[1] / RPM_REF) ** 3 for p in wp]
            y = [p[3] for p in wp]
            try:
                p0, p3 = _lin(x, y)
            except ValueError:
                p0 = p3 = None
            if p3 is not None and p3 > 0:
                rms = math.sqrt(sum((v - p0 - p3 * u) ** 2 for u, v in zip(x, y)) / len(y))
                cur.rms_w = round(rms, 2)
                if max(y) - min(y) >= POWER_MIN_SPAN_W and rms <= POWER_MAX_RMS_W:
                    cur.p0, cur.p3 = p0, p3
        return cur

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("floor_duty", "floor_rpm", "rpm_a", "rpm_b", "flow_c", "flow_f0", "duty_max",
                                              "p0", "p3", "rms_w", "ts", "points")}

    @classmethod
    def from_dict(cls, d: dict | None) -> "PumpCurve | None":
        try:
            return cls(**{k: d[k] for k in ("floor_duty", "floor_rpm", "rpm_a", "rpm_b", "flow_c", "flow_f0", "duty_max")},
                       p0=d.get("p0"), p3=d.get("p3"), rms_w=d.get("rms_w"), ts=float(d.get("ts", 0.0)),
                       points=list(d.get("points") or []))
        except (KeyError, TypeError, ValueError):
            return None

    def summary(self) -> dict:
        return {"rpm": f"max({self.floor_rpm:.0f}, {self.rpm_a:.0f} + {self.rpm_b:.1f}·duty)",
                "flow_l_min": f"{self.flow_c:.5f}·rpm {self.flow_f0:+.2f}",
                "pump_w": None if self.p0 is None else f"{self.p0:.1f} + {self.p3:.1f}·(rpm/2000)³",
                "power_fit_rms_w": self.rms_w, "floor_duty": self.floor_duty, "max_duty": self.duty_max}


def best_duty(curve: PumpCurve, q_kw: float, wk: float | None, min_flow: float, dt_k: float) -> tuple[int, str]:
    """The duty for heat q (kW) while running. wk: compressor W per K warmer water (None: unknown). With a power
    curve and wk: the least pump W + wk·½ΔT; else the lowest duty with ΔT ≤ dt_k. Never below min_flow."""
    ok = [d for d in curve.duties() if curve.flow(d) >= min_flow] or [curve.duty_max]
    if curve.p0 is not None and wk is not None and q_kw > 0:
        d = min(ok, key=lambda d: curve.watts(d) + wk * delta_t(q_kw, curve.flow(d)) / 2.0)
        return d, (f"least pump + compressor: {curve.flow(d):.1f} l/min, ΔT {delta_t(q_kw, curve.flow(d)):.1f} K, "
                   f"pump {curve.watts(d):.0f} W ({wk:.0f} W/K)")
    if q_kw > 0:
        d = next((d for d in ok if delta_t(q_kw, curve.flow(d)) <= dt_k), ok[-1])
        return d, f"ΔT {delta_t(q_kw, curve.flow(d)):.1f} K (target {dt_k:g} K): {curve.flow(d):.1f} l/min"
    return ok[0], "no heat planned"


@dataclass
class Calibration:
    """Steps the duty through a grid around the user's own, holds each CAL_SETTLE_S + CAL_MEASURE_S and averages
    the readings; then back to the user's duty. update() returns the duty to command now (or None)."""
    base: int
    grid: list[int]
    started: float
    k: int = 0
    since: float = 0.0
    acc: list = field(default_factory=list)
    points: list = field(default_factory=list)
    tacc: list = field(default_factory=list)
    temps: list = field(default_factory=list)   # per point: (duty, flow, inlet, outlet, exchanger, air) means
    done: bool = False
    why: str | None = None

    @staticmethod
    def make_grid(base: int, lo: float, hi: float, wide: bool = False) -> list[int]:
        """The duties around the user's: CAL_BELOW below to CAL_ABOVE above in CAL_STEP; wide (test mode): twice the
        step to well above (CAL_WIDE_ABOVE), for the high-flow end of the curve and the drop over the unit."""
        if wide:
            return [d for d in range(int(base - CAL_BELOW), int(base + CAL_WIDE_ABOVE) + 1, int(2 * CAL_STEP)) if lo <= d <= hi]
        start = base - CAL_BELOW
        return [d for d in range(int(start), int(base + CAL_ABOVE) + 1, int(CAL_STEP)) if lo <= d <= hi]

    @staticmethod
    def duration_s(n: int) -> float:
        return n * (CAL_SETTLE_S + CAL_MEASURE_S)

    @classmethod
    def start(cls, now: float, base: int, lo: float, hi: float, wide: bool = False) -> "Calibration":
        return cls(base=int(base), grid=cls.make_grid(int(base), lo, hi, wide), started=now, since=now)

    def duty_now(self) -> int:
        return self.base if self.done else self.grid[self.k]

    def update(self, now: float, rpm: float | None, flow: float | None, watts: float | None,
               temps: tuple | None = None) -> int:
        """temps: (inlet, outlet, exchanger, air) readings: their means per point show the water's drop over the unit
        at each flow (a heat loss grows at low flow, a sensor difference stays the same)."""
        if self.done:
            return self.base
        t = now - self.since
        if t >= CAL_SETTLE_S and rpm is not None and flow is not None:
            self.acc.append((rpm, flow, watts))
            if temps is not None and all(v is not None for v in temps):
                self.tacc.append(temps)
        if t >= CAL_SETTLE_S + CAL_MEASURE_S:
            a = self.acc
            if a:
                w = [x[2] for x in a if x[2] is not None]
                self.points.append((self.grid[self.k], sum(x[0] for x in a) / len(a), sum(x[1] for x in a) / len(a),
                                    sum(w) / len(w) if len(w) >= len(a) / 2 else None))
                if len(self.tacc) >= len(a) / 2:
                    tt = self.tacc
                    self.temps.append((self.grid[self.k], round(sum(x[1] for x in a) / len(a), 2),
                                       *(round(sum(x[i] for x in tt) / len(tt), 3) for i in range(4))))
            self.k += 1
            self.acc, self.tacc, self.since = [], [], now
            if self.k >= len(self.grid):
                self.done = True
        return self.duty_now()

    def abort(self, why: str) -> None:
        self.done, self.why = True, why

    def progress(self, now: float) -> dict:
        return {"duty": self.duty_now(), "point": min(self.k + 1, len(self.grid)), "of": len(self.grid),
                "minutes_left": round(max(0.0, self.duration_s(len(self.grid) - self.k) - (now - self.since)) / 60, 1),
                "aborted": self.why}
