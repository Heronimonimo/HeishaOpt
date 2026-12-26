"""The heat pump's own circulation pump: measured (calibration) and steered (pump duty per plan step).

HeishaMon's *Max pump duty* (SET15) is the speed command of the pump. Measured on a WH-MDC05J3E5 (3 Dec 2026,
compressor off): the speed follows the duty in a straight line above a floor (duty 80 = 1400 rpm there; lower
values are accepted and do nothing), the flow is proportional to the speed (a closed loop: resistance ∝ flow²),
and the electricity follows the speed cubed (the affinity laws), plus a few watts for the pump's electronics:

    rpm   = max(floor, a + b·duty)
    flow  = c·rpm + f0                       (l/min)
    pump  = p0 + p3·(rpm / 2000)³            (W)

The calibration measures the speed and the flow on each heat pump with the compressor off (it holds the compressor
off itself, about 15 minutes): a series of duties around the user's own, about a minute each, then the user's duty
again. A minute is too short for an S0 meter to show the pump's watts, so the power curve (watts per speed: the
pump's own) stays the earlier calibration's, else the pump's electricity comes from the history fit
(models/aux_loads.PassivePump; 21 Dec 2026, #72).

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

from ..config import CFG
from .unit_view import cw                    # the heating liquid: kW per (l/min · K)
from .rounding import rnd

_P = CFG["pump"]
CAL_STEP = _P["cal_step"]              # duty step of the calibration
CAL_BELOW = _P["cal_below"]            # from this far below the user's duty ...
CAL_ABOVE = _P["cal_above"]            # ... to this far above it
CAL_WIDE_ABOVE = _P["cal_wide_above"]  # in test mode: to this far above it, in steps twice as large
CAL_GAP_S = _P["cal_gap_s"]            # a missing reading for longer than this stops the calibration
CAL_SETTLE_S = _P["cal_settle_s"]      # per duty: wait this long (the pump ramps in seconds) ...
CAL_MEASURE_S = _P["cal_measure_s"]    # ... then average this long
CAL_STOP_WAIT_S = _P["cal_stop_wait_s"]  # the compressor must have stopped within this after the press
CAL_STUCK_POINTS = _P["cal_stuck_points"]  # the speed flat over this many duties: the pump does not follow the duty
CAL_SEARCH_STEP = _P["cal_search_step"]  # ... or all of them are above its top speed: look lower in these steps
CAL_SEARCH_S = _P["cal_search_s"]      # ... each averaged this long
CAL_SEARCH_BELOW = _P["cal_search_below"]
CAL_SEARCH_POINTS = _P["cal_search_points"]
STUCK_WHY = "the pump does not follow the max pump duty while the compressor is off"
FLOOR_RPM = _P["floor_rpm"]            # rpm: points within this of the lowest speed are at the floor
POWER_MIN_SPAN_W = _P["power_min_span_w"]  # the power curve is used when the pump's watts span at least this ...
POWER_MAX_RMS_W = _P["power_max_rms_w"]    # ... and the cubic fits within this (else: a fixed ΔT instead)
DUTY_BAND = _P["duty_band"]            # a running duty is changed only when the best one is this far off ...
LIVE_TAU_S = _P["live_tau_s"]          # s: the live correction follows the readings with this time constant
LIVE_STEADY_S = _P["live_steady_s"]    # s: a duty must stand this long before its speed counts
LIVE_MAX_AGE_S = _P["live_max_age_d"] * 86400.0
LIVE_CAP_RPM = _P["live_cap_rpm"]      # rpm: this far below the others' offset: a ceiling
LIVE_FLOW_RANGE = tuple(_P["live_flow_range"])
RPM_REF = _P["rpm_ref"]   # rpm: the reference speed of the fitted cubic pump power


def delta_t(q_kw: float, flow_lpm: float) -> float:
    """ΔT over the radiators (K) for heat q at a flow."""
    return q_kw / (cw() * flow_lpm)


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
    rpm_seen: dict = field(default_factory=dict)  # live (LiveTrim.apply): duty → speed measured while running
    rpm_cap: float | None = None                  # the highest speed reached (the calibration's, or live)
    aux_w: float | None = None     # W the unit drew besides the pump while calibrating (the Electronics and the Unit
                                   # heaters then on, ADR-0010); None: a curve from before (the Electronics only)

    def rpm(self, duty: float) -> float:
        seen = self.rpm_seen.get(int(round(duty)))
        if seen is not None:
            r = seen
        elif duty <= self.floor_duty:
            r = self.floor_rpm                         # measured: at and below the floor duty the speed is the floor
        else:
            r = max(self.floor_rpm, self.rpm_a + self.rpm_b * duty)
        return r if self.rpm_cap is None else min(r, self.rpm_cap)

    def flow(self, duty: float) -> float:
        return self.flow_c * self.rpm(duty) + self.flow_f0

    def watts(self, duty: float) -> float | None:
        if self.p0 is None:
            return None
        return self.p0 + self.p3 * (self.rpm(duty) / RPM_REF) ** 3

    def watts_at_flow(self, lpm: float) -> float | None:
        """The pump's power at a flow (the speed for it, within the calibrated range); None without a power curve."""
        if self.p0 is None or self.flow_c <= 0:
            return None
        lo, hi = self.rpm(self.floor_duty), self.rpm(self.duty_max)
        rpm = min(hi, max(lo, (lpm - self.flow_f0) / self.flow_c))
        return self.p0 + self.p3 * (rpm / RPM_REF) ** 3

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
        # the pump's top speed (#145): from there a higher duty gives nothing more, so those points are not on the line
        hi = max(p[1] for p in pts)
        top = [p for p in above if hi - p[1] <= FLOOR_RPM]
        cap = sum(p[1] for p in top) / len(top) if len(top) >= 2 else None
        if cap is not None:
            above = [p for p in above if p not in top]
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
                  duty_max=int(max(p[0] for p in pts) if cap is None else min(p[0] for p in top)), ts=ts,
                  points=[list(p) for p in pts], rpm_cap=cap)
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
                cur.rms_w = rnd(rms, "power_w")
                if max(y) - min(y) >= POWER_MIN_SPAN_W and rms <= POWER_MAX_RMS_W:
                    cur.p0, cur.p3 = p0, p3
        return cur

    def keep_power(self, old: "PumpCurve | None") -> "PumpCurve":
        """A calibration without watts (short holds) keeps the earlier curve's power curve: watts per speed belong to
        the pump (the affinity law), the speed and the flow per duty are measured again."""
        if self.p0 is None and old is not None and old.p0 is not None:
            self.p0, self.p3, self.rms_w, self.aux_w = old.p0, old.p3, old.rms_w, old.aux_w
        return self

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("floor_duty", "floor_rpm", "rpm_a", "rpm_b", "flow_c", "flow_f0",
                                              "duty_max",
                                              "p0", "p3", "rms_w", "ts", "points", "aux_w", "rpm_cap")}

    @classmethod
    def from_dict(cls, d: dict | None) -> "PumpCurve | None":
        try:
            return cls(**{k: d[k] for k in ("floor_duty", "floor_rpm", "rpm_a", "rpm_b", "flow_c", "flow_f0",
                                            "duty_max")},
                       p0=d.get("p0"), p3=d.get("p3"), rms_w=d.get("rms_w"), ts=float(d.get("ts", 0.0)),
                       points=list(d.get("points") or []), aux_w=d.get("aux_w"), rpm_cap=d.get("rpm_cap"))
        except (KeyError, TypeError, ValueError):
            return None

    def summary(self) -> dict:
        return {"rpm": f"max({self.floor_rpm:.0f}, {self.rpm_a:.0f} + {self.rpm_b:.1f}·duty)",
                "flow_l_min": f"{self.flow_c:.5f}·rpm {self.flow_f0:+.2f}",
                "pump_w": None if self.p0 is None else f"{self.p0:.1f} + {self.p3:.1f}·(rpm/2000)³",
                "power_fit_rms_w": self.rms_w, "floor_duty": self.floor_duty, "max_duty": self.duty_max,
                "top_rpm": None if self.rpm_cap is None else round(self.rpm_cap)}


class LiveTrim:
    """The calibrated curve corrected by what the pump does while the compressor runs (pure logic). The calibration
    runs with the compressor off; running, the same duty can give another speed (8 Dec: duty 94 1888 rpm against
    1955, about −70 rpm over the range) and the speed may stop at a ceiling (duty 130: 3100 rpm, the line 3276). The
    flow per speed (the circuit: valves, a bypass) is stable but is followed as well. Learned per duty while a duty
    stands LIVE_STEADY_S with the compressor running: its speed (EMA, LIVE_TAU_S), and the measured flow ÷ the
    calibrated flow at the measured speed. apply() gives the curve to steer with: a measured duty its own speed,
    the others the line + the median offset of the measured ones, at most a ceiling (a measured duty more than
    LIVE_CAP_RPM below that offset), the flow scaled."""

    def __init__(self) -> None:
        self.seen: dict[int, list] = {}         # duty → [rpm, last update ts]
        self.flow_k = 1.0
        self._flow_ts: float | None = None
        self._duty: int | None = None
        self._since: float | None = None

    def update(self, now: float, curve: "PumpCurve", duty: float | None, rpm: float | None, flow: float | None,
               running: bool) -> None:
        if not running or duty is None or rpm is None or rpm < _P["running_rpm_min"]:
            self._duty = self._since = None
            self._flow_ts = None
            return
        d = int(round(duty))
        if d != self._duty:
            self._duty, self._since = d, now
            return
        if now - self._since < LIVE_STEADY_S:
            return
        e = self.seen.get(d)
        if e is None or now - e[1] > LIVE_MAX_AGE_S:
            self.seen[d] = [float(rpm), now]
        else:
            a = 1.0 - math.exp(-max(0.0, now - e[1]) / LIVE_TAU_S)
            self.seen[d] = [e[0] + a * (rpm - e[0]), now]
        if flow is not None and flow > 1.0:
            ref = curve.flow_c * rpm + curve.flow_f0          # the calibrated flow at the speed measured
            if ref > 1.0:
                r = max(LIVE_FLOW_RANGE[0], min(LIVE_FLOW_RANGE[1], flow / ref))
                if self._flow_ts is not None and 0 < now - self._flow_ts <= _P["flow_fresh_s"]:
                    self.flow_k += (1.0 - math.exp(-(now - self._flow_ts) / LIVE_TAU_S)) * (r - self.flow_k)
                self._flow_ts = now

    def _fresh(self, now: float) -> dict[int, float]:
        return {d: e[0] for d, e in self.seen.items() if now - e[1] <= LIVE_MAX_AGE_S}

    def offset_cap(self, curve: "PumpCurve", now: float) -> tuple[float, float | None]:
        """(rpm offset of the line, ceiling or None) from the measured duties above the floor; a duty above the
        calibrated top speed says nothing about the line."""
        known = curve.rpm_cap
        res = {d: r - (curve.rpm_a + curve.rpm_b * d) for d, r in self._fresh(now).items()
               if d > curve.floor_duty and (known is None or curve.rpm_a + curve.rpm_b * d < known)}
        if not res:
            return 0.0, known
        vals = sorted(res.values())
        off = vals[len(vals) // 2]
        capped = [d for d, v in res.items() if v < off - LIVE_CAP_RPM]
        if capped and len(res) - len(capped) >= 1:
            off = sorted(v for d, v in res.items() if d not in capped)[(len(res) - len(capped)) // 2]
            cap = min(self.seen[d][0] for d in capped)
            # a ceiling only above the duties that reach their speed
            if all(d > max(k for k in res if k not in capped) for d in capped):
                return off, cap if known is None else min(cap, known)
        return off, known

    def apply(self, curve: "PumpCurve", now: float) -> "PumpCurve":
        if not self.seen and self.flow_k == 1.0:
            return curve
        off, cap = self.offset_cap(curve, now)
        k = self.flow_k
        return PumpCurve(floor_duty=curve.floor_duty, floor_rpm=curve.floor_rpm, rpm_a=curve.rpm_a + off,
                         rpm_b=curve.rpm_b, flow_c=curve.flow_c * k, flow_f0=curve.flow_f0 * k,
                         duty_max=curve.duty_max, p0=curve.p0, p3=curve.p3, rms_w=curve.rms_w, ts=curve.ts,
                         points=curve.points, rpm_seen=self._fresh(now), rpm_cap=cap, aux_w=curve.aux_w)

    def info(self, curve: "PumpCurve | None", now: float) -> dict:
        off, cap = self.offset_cap(curve, now) if curve is not None else (0.0, None)
        return {"rpm_offset": round(off), "rpm_ceiling": None if cap is None else round(cap),
                "flow_per_rpm_vs_calibration": rnd(self.flow_k, "ratio"),
                "duties_seen": {str(d): round(r) for d, r in sorted(self._fresh(now).items())}}

    def to_dict(self) -> dict:
        return {"seen": {str(d): e for d, e in self.seen.items()}, "flow_k": self.flow_k}

    @classmethod
    def from_dict(cls, d: dict | None) -> "LiveTrim":
        t = cls()
        try:
            t.seen = {int(k): [float(v[0]), float(v[1])] for k, v in ((d or {}).get("seen") or {}).items()}
            t.flow_k = max(LIVE_FLOW_RANGE[0], min(LIVE_FLOW_RANGE[1], float((d or {}).get("flow_k", 1.0))))
        except (TypeError, ValueError, IndexError):
            t = cls()
        return t


@dataclass
class Calibration:
    """Steps the duty through a grid around the user's own, holds each CAL_SETTLE_S + CAL_MEASURE_S and averages
    the readings; then back to the user's duty. update() returns the duty to command now (or None).

    When the speed does not move over the first duties the user's own may lie above the pump's top speed (#145: 42 l/min
    at duty 180-192, falling below about 130). With `lowest` set it then looks lower, in larger and shorter steps, until
    the speed falls, and calibrates around that duty; without one, or when it never falls, the pump does not follow."""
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
    lowest: int | None = None                   # the lowest duty to look at; None: do not look below the grid
    top_rpm: float | None = None                # looking lower: the speed at the first duties ...
    top: list = field(default_factory=list)     # ... and the points at that speed
    searched: bool = False                      # the grid is around a duty found by looking lower

    @staticmethod
    def make_grid(base: int, lo: float, hi: float, wide: bool = False, floor: int | None = None) -> list[int]:
        """The duties around the user's: CAL_BELOW below to CAL_ABOVE above in CAL_STEP; wide (test mode): twice the
        step to well above (CAL_WIDE_ABOVE), for the high-flow end of the curve and the drop over the unit.
        floor: the Model's duty floor (manifest pump.duty_floor; a lower duty runs as it): the grid starts there at
        the lowest and keeps its length, so no point repeats the floor (J and L: 80, 15 Dec 2026)."""
        start, end = base - CAL_BELOW, base + (CAL_WIDE_ABOVE if wide else CAL_ABOVE)
        if floor is not None and start < floor:
            start, end = floor, end + (floor - start)
            lo = max(lo, floor)
        return [d for d in range(int(start), int(end) + 1, int(2 * CAL_STEP if wide else CAL_STEP)) if lo <= d <= hi]

    @staticmethod
    def duration_s(n: int) -> float:
        return n * (CAL_SETTLE_S + CAL_MEASURE_S)

    @classmethod
    def start(cls, now: float, base: int, lo: float, hi: float, wide: bool = False,
              floor: int | None = None, search: bool = False) -> "Calibration":
        """search: look below the grid when the pump runs one speed over the first duties."""
        return cls(base=int(base), grid=cls.make_grid(int(base), lo, hi, wide, floor), started=now, since=now,
                   lowest=int(max(lo, floor or lo)) if search else None)

    def searching(self) -> bool:
        return self.top_rpm is not None and not self.searched

    def _hold_s(self) -> float:
        return CAL_SETTLE_S + (CAL_SEARCH_S if self.searching() else CAL_MEASURE_S)

    def _restart(self, grid: list[int], points: list) -> None:
        self.grid, self.k, self.points, self.temps = grid, 0, points, []

    def _search_from(self) -> bool:
        """Start looking lower; False: nothing lower to look at, or done before."""
        if self.lowest is None or self.searched or self.grid[0] <= self.lowest:
            return False
        self.top_rpm = sum(p[1] for p in self.points) / len(self.points)
        self.top = list(self.points)
        self._restart([*range(self.grid[0] - CAL_SEARCH_STEP, self.lowest, -CAL_SEARCH_STEP), self.lowest], [])
        return True

    def _found(self, duty: int) -> None:
        """The speed falls at this duty: calibrate from well below it to the lowest duty that gave the top speed. The
        two lowest points at the top speed stay: they show the curve its end."""
        ends = sorted(self.top)[:2]
        low, high = max(self.lowest, duty - CAL_SEARCH_BELOW), ends[0][0]
        self.searched = True
        self._restart(list(range(low, high, max(CAL_STEP, math.ceil((high - low) / CAL_SEARCH_POINTS)))), ends)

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
        if t >= self._hold_s():
            a = self.acc
            if a:
                w = [x[2] for x in a if x[2] is not None]
                self.points.append((self.grid[self.k], sum(x[0] for x in a) / len(a), sum(x[1] for x in a) / len(a),
                                    sum(w) / len(w) if len(w) >= len(a) / 2 else None))
                if len(self.tacc) >= len(a) / 2:
                    tt = self.tacc
                    self.temps.append((self.grid[self.k], rnd(sum(x[1] for x in a) / len(a), "temperature"),
                                       *(rnd(sum(x[i] for x in tt) / len(tt), "temperature") for i in range(4))))
            self.k += 1
            self.acc, self.tacc, self.since = [], [], now
            if self.searching():
                if self.points and self.points[-1][1] < self.top_rpm - FLOOR_RPM:
                    self._found(self.points[-1][0])
                else:
                    self.top = self.top + self.points[-1:]
                    if self.k >= len(self.grid):
                        self.abort(STUCK_WHY)
            elif self.stuck() and not self._search_from():
                self.abort(STUCK_WHY)
            elif self.k >= len(self.grid):
                self.done = True
        return self.duty_now()

    def stuck(self) -> bool:
        """The speed has not moved more than FLOOR_RPM over the first CAL_STUCK_POINTS duties (#72: the pump ran its
        own 1550 rpm at duty 118-130 with the compressor off): it does not follow the duty."""
        r = [p[1] for p in self.points]
        return len(r) >= CAL_STUCK_POINTS and max(r) - min(r) <= FLOOR_RPM

    def abort(self, why: str) -> None:
        self.done, self.why = True, why

    def progress(self, now: float) -> dict:
        left = (len(self.grid) - self.k) * self._hold_s() - (now - self.since)
        if self.searching():
            left += self.duration_s(CAL_SEARCH_POINTS)
        return {"phase": "measuring", "duty": self.duty_now(), "point": min(self.k + 1, len(self.grid)),
                "of": len(self.grid),
                "minutes_left": rnd(max(0.0, left) / 60, "duration"),
                "aborted": self.why}
