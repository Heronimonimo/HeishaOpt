"""The measured history and its corrections: one place where every reading of the water side is made right before a
model sees it, live or from the recorder.

Sections:
- the pump and the circuit (the water side's own physics: pump electricity, pressure drop);
- the flow sensor's zero (FlowZero) and the water sensors' absolute offset (WaterCal), and correct_history_rows: the
  one correction every path uses (the fits, the unit calibration, the live comparison): the flow sensor's zero on the
  flow and the flow-based heat, and the water offset OF EACH DAY on the outlet, the inlet and the lowest outlet; rows
  with a heat meter's statistics (history/heat_meter.correct_meter_rows, marked `meter`) take its values instead and
  are skipped here;
- the recorder's statistics (hourly and 5-minute rows; Home Assistant is imported only when they are fetched, so the
  rest runs without it, e.g. in the model build);
- the measured saving's 5-minute rows from the recorder (fetch_saving_rows; HeishaOpt keeps no history file);
- the heat counters (HeatCounters): heat delivered, and heat removed by cooling and by defrost."""
from __future__ import annotations

import bisect
import logging
import math
import statistics as _st
from datetime import datetime, timedelta

from ..models.physics import P_ATM_MPA            # gauge → absolute (physics.yaml)
from ..config import CFG
from ..models.power_units import unit_kind
from ..const import (SRC_BOILER_ACTIVE, SRC_BOILER_HEAT, SRC_DHW, SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_INLET, SRC_OUTDOOR,
                    SRC_HEATER_H, SRC_HP_PRESSURE, SRC_OUT_HP, SRC_OUTLET, SRC_ROOM, SRC_PUMP,
                    SRC_PUMP_SPEED, SRC_PIPE, SRC_HEX_OUT, SRC_DISCHARGE, SRC_INSIDE_PIPE, SRC_EVA_OUT, SRC_IPM,
                     SRC_FAN,
                    SRC_TANK_DELTA, SRC_TANK_ELEC, SRC_TANK_RUN_MODE, SRC_TANK_TARGET, SRC_TANK_TEMP, SRC_VALVE)
from ..models.rounding import rnd
from ..models.units import ROW_S
from . import heat_meter as _hm

_LOGGER = logging.getLogger(__name__)

HEAT_POWER_ENTITY = "sensor.wpo_heat_power"   # the integration's own Heat power: all heat into the water incl. the tank
# (flow × ΔT, corrected; sensor.py). Until 0.28 it held the heat into the house only (0 while heating the tank).
HOUSE_HEAT_POWER_ENTITY = "sensor.wpo_house_heat_power"   # the House heat power: into the house only (the house fits);
# its statistics are completed before they begin from HEAT_POWER_ENTITY, which then had this meaning (_fetch)


# the ranges a fit saw (house_envelope, envelope)
HEATING_KW = CFG["fit"]["heating_kw"]                  # kW: less heat in an hour is not heating
ENVELOPE_MIN_H = CFG["fit"]["envelope_min_h"]
ENVELOPE_MIN_ROWS = CFG["fit"]["envelope_min_rows"]


# ========================================================================================== the pump and the circuit
# The water side between the heat pump and the house: the pump and the circuit's resistance. Separate from the
# Fitted model (the heat pump's side) because it changes with the house: thermostatic valves, pump settings,
# the fancoils in cooling, our own pump steering.
#
# The pump's electricity is the installation's calibrated pump curve, else a passive fit on its own 5-minute history,
# else none (heatpump/pump_live.Pump.pump_kw_at, models/aux_loads.py, ADR-0010); no pump constants here.


# ------------------------------------------------------------------------------------------ the flow sensor's zero
# HeishaMon's flow sensor (a vortex sensor; ±0.3–0.5 l/min by spec) can read a creeping zero offset: on the developer's
# unit it read 0.13 l/min with the pump off for years, then crept to 1.56 l/min over three months (Dec 2023 – Mar
# 2024, reset on 13 March) and again from July 2026 (0.85–0.95 l/min in December), flow and heat reading 5–8 % high.
# A vortex sensor cannot sense below ~2 l/min, so a reading with the pump off is an electrical zero shift, which
# shifts the whole range: corrected flow = (measured − (zero − ZERO_OK)) × gain, the zero measured at every pump stop.
ZERO_OK = CFG["flow_zero"]["zero_ok_lpm"]   # l/min: the sensor's healthy reading with the pump off
SETTLE_S = CFG["flow_zero"]["settle_s"]   # s after the pump stops before its zero counts
MAX_LPM = CFG["flow_zero"]["max_lpm"]     # l/min: above this the water still flows: not a zero (#50)
STALE_S = CFG["flow_zero"]["stale_s"]   # s: no zero measurement for this long → stale (the last one is held)
ALERT_LPM = CFG["flow_zero"]["alert_lpm"]   # l/min of offset: worth checking the sensor's connector / the filter


def _EV_TS(e: tuple) -> float:
    """A zero event's time (bisect's key)."""
    return e[0]


class FlowZero:
    """Tracks the flow sensor's zero from the moments the pump is off (compressor off too) and corrects the flow.
    Each pump stop of at least SETTLE_S gives one zero (the median of its settled samples); between stops the offset
    is interpolated linearly in time (it creeps), after the last one it is held."""

    def __init__(self, gain: float = 1.0):
        self.gain = gain
        self.events: list[tuple[float, float]] = []    # (time, zero reading l/min)
        self._stop_ts: float | None = None
        self._samples: list[float] = []
        self.rejected: list[tuple[float, float]] = []  # (time, reading) of zeros refused: above MAX_LPM (diagnostics)

    def sample(self, ts: float, flow: float | None, pump_rpm: float | None, compressor_hz: float | None) -> None:
        """Feed a live reading. Pump off (0 rpm), compressor off and the flow itself near 0: a zero sample once
        settled. The pump speed alone is not trusted (#50: a zero of 20.77 l/min recorded while the water flowed):
        while the flow reads MAX_LPM or more the water has not stopped, and the settle starts again."""
        off = pump_rpm is not None and pump_rpm < 1 and (compressor_hz or 0) < 1
        if off and flow is not None:
            if flow >= MAX_LPM:
                self._stop_ts, self._samples = None, []   # still flowing (or again): no samples; the settle
                return                                    # counts from the first reading below MAX_LPM
            if self._stop_ts is None:
                self._stop_ts = ts
            if ts - self._stop_ts >= SETTLE_S:
                self._samples.append(flow)
            return
        self._close(ts)

    def _close(self, ts: float) -> None:
        if len(self._samples) >= 3:
            v = sorted(self._samples)
            self.add_event(self._stop_ts + SETTLE_S, v[len(v) // 2])
        self._stop_ts, self._samples = None, []

    def add_event(self, ts: float, zero: float) -> bool:
        """A zero measurement; one of MAX_LPM or more (live, from history or restored) is refused and the last
        accepted one stays in force. Returns whether it was taken."""
        if zero >= MAX_LPM:
            self.rejected = (self.rejected + [(ts, zero)])[-10:]
            return False
        self.events.append((ts, zero))
        self.events.sort()
        return True

    def offset(self, ts: float) -> float:
        """The zero offset (l/min above the healthy zero) at a time: interpolated between pump stops, held after the
        last one, 0 before the first (an offset found now is never carried back into clean history)."""
        if not self.events:
            return 0.0
        ev = self.events
        if ts < ev[0][0]:
            return 0.0                                 # before the first known zero: unknown, not corrected
        if ts >= ev[-1][0]:
            z = ev[-1][1]
        else:
            i = bisect.bisect_right(ev, ts, key=_EV_TS)
            (t0, z0), (t1, z1) = ev[i - 1], ev[i]
            z = z0 + (z1 - z0) * (ts - t0) / max(1e-9, t1 - t0)
        return max(0.0, z - ZERO_OK)

    def uncertain(self, ts: float, gap_s: float = CFG["flow_zero"]["uncertain_gap_days"] * 86400.0,
                  lpm: float = CFG["flow_zero"]["uncertain_lpm"]) -> bool:
        """The zero at ts is not known well: no measurement within gap_s, and an offset around it (a neighbour above
        lpm, or the two neighbours differ by more): then the flow-based heat of that time should not be trusted."""
        if not self.events:
            return False
        i = bisect.bisect_left(self.events, ts, key=_EV_TS)
        near = [self.events[j] for j in (i - 1, i) if 0 <= j < len(self.events)]
        if any(abs(t - ts) <= gap_s for t, _ in near):
            return False
        offs = [max(0.0, z - ZERO_OK) for _, z in near]
        return max(offs) > lpm or (len(offs) == 2 and abs(offs[0] - offs[1]) > lpm)

    def corrected(self, ts: float, flow: float | None) -> float | None:
        if flow is None:
            return None
        return max(0.0, (flow - self.offset(ts)) * self.gain)

    def stale(self, now: float) -> bool:
        return not self.events or now - self.events[-1][0] > STALE_S

    def info(self, now: float) -> dict:
        off = self.offset(now)
        return {"zero_offset_lpm": rnd(off, "flow_lpm"), "last_zero": self.events[-1][0] if self.events else None,
                "stale": self.stale(now), "check_sensor": off > ALERT_LPM, "gain": self.gain,
                "rejected_zeros": [[t, rnd(z, "flow_lpm")] for t, z in self.rejected[-5:]]}


def zeros_from_hours(rows: list[dict]) -> list[tuple[float, float]]:
    """Zero events from history: hours (or 5-minute periods) with the pump fully off (max rpm 0) and the compressor
    off; rows need ts, lpm, rpm_max, hz_max. One event per period, its median flow."""
    return [(r["ts"], r["lpm"]) for r in rows
            if r.get("lpm") is not None and r.get("rpm_max") is not None and r["rpm_max"] < 1
            and (r.get("hz_max") or 0) < 1]


def seed_from_rows(fz: FlowZero, rows: list[dict], min_gap_s: float = 3600.0) -> int:
    """Add zero events from history rows (pump fully off: prpm_max < 1, compressor off: fmax < 1, a flow reading),
    skipping any within min_gap_s of an event already known (the live ones). Returns how many were added."""
    have = sorted(t for t, _ in fz.events)
    new = []
    for ts, z in zeros_from_hours([{"ts": r.get("ts"), "lpm": r.get("lpm"), "rpm_max": r.get("prpm_max"),
                                    "hz_max": r.get("fmax")} for r in rows if r.get("ts") is not None]):
        i = bisect.bisect_left(have, ts)               # the nearest known ones on either side
        if any(abs(ts - t) < min_gap_s for t in have[max(0, i - 1):i + 1]):
            continue
        if z >= MAX_LPM:
            fz.add_event(ts, z)                        # refused there, and noted
            continue
        have.insert(i, ts)
        new.append((ts, z))
    fz.events = sorted(fz.events + new)
    return len(new)


def seed_history(fz: FlowZero, *row_sets: list[dict]) -> int:
    """The flow zero's events from every history row set, before any of them is corrected (a zero seen only in the
    5-minute data then corrects the hourly rows too). Returns how many were added."""
    return sum(seed_from_rows(fz, rows) for rows in row_sets)


def correct_rows(rows: list[dict], fz: FlowZero, skip_house_since: float | None = None) -> int:
    """Correct the pump flow (lpm) and the flow-based heat (q = flow × cp × ΔT, HeishaMon's and the house heat power) of
    history rows for the flow sensor's zero offset. Rows marked q_house (the integration's own house heat power) at or
    after skip_house_since were recorded with the corrected flow already and keep their heat. Returns rows corrected."""
    n = 0
    for r in rows:
        lpm, ts = r.get("lpm"), r.get("ts")
        if lpm is None or ts is None or r.get("meter"):    # the heat meter's: the truth, not corrected
            continue
        r["q_ok"] = not fz.uncertain(ts)               # the heat of a time with an unknown zero: not trusted in fits
        off = fz.offset(ts)
        if off <= 0 or lpm <= off + 3.0:
            continue
        k = (lpm - off) / lpm
        r["lpm"] = lpm - off
        if (r.get("q") is not None and not (r.get("q_house") and skip_house_since is not None
                                            and ts >= skip_house_since)):
            r["q"] *= k
        n += 1
    return n


# ----------------------------------------------------------------------------------------------- the Water loop model
# The water side as its own model with its own short window (the last days of 5-minute data; the circuit changes:
# valves, a fancoil on or off, the pump steering): the water's heat capacity and the emitter law (model.water_step),
# the circuit as flow per pump rpm (a bypass or closing valves shift it), and the range it was fitted on.
# a relative change of flow per rpm against the fit's median: the circuit has changed
CIRCUIT_SHIFT = CFG["flow_zero"]["circuit_shift"]


def circuit_ratio(rows: list[dict]) -> dict | None:
    """Flow (l/min, corrected) per 1000 pump rpm over the rows with the pump running: median, spread, n."""
    v = sorted(r["lpm"] / r["prpm"] * 1000 for r in rows
               if r.get("lpm") is not None and r.get("prpm") and r["prpm"] > CFG["pump"]["running_rpm_min"]
               and r["lpm"] > 3)
    if len(v) < 24:
        return None
    return {"lpm_per_krpm": rnd(v[len(v) // 2], "flow_lpm"), "p10": rnd(v[len(v) // 10], "flow_lpm"),
            "p90": rnd(v[9 * len(v) // 10], "flow_lpm"),
            "n": len(v)}


def _range(v: list, least: int) -> list | None:
    """[low, high] of the sorted values without the outer 2 % at each end; None with fewer than `least`."""
    return [rnd(v[len(v) // 50], "envelope"), rnd(v[-1 - len(v) // 50], "envelope")] if len(v) >= least else None


def house_envelope(rows: list[dict], days: int) -> dict:
    """The range the house fit saw (hourly rows of its window, the heat on): outdoor, heat, room, wind, sun."""
    def rng(k, on=False):
        v = sorted(r[k] for r in rows if r.get(k) is not None and (not on or (r.get("q") or 0) >= HEATING_KW))
        return _range(v, ENVELOPE_MIN_H)
    return {"outdoor": rng("out"), "heat_kw": rng("q", True), "room": rng("room"), "wind": rng("wind"),
            "sun": rng("irr"),
            "window_days": days, "hours": len(rows)}


def envelope(rows: list[dict]) -> dict:
    """The range the Water loop fit saw (5-minute rows heating): flow, water (outlet/inlet), heat, room, days."""
    on = [r for r in rows if (r.get("q") or 0) >= 0.5]
    def rng(k):
        v = sorted(r[k] for r in on if r.get(k) is not None)
        return _range(v, ENVELOPE_MIN_ROWS)
    ts = [r["ts"] for r in rows if r.get("ts")]
    return {"lpm": rng("lpm"), "outlet": rng("flow"), "inlet": rng("inlet"), "heat_kw": rng("q"), "room": rng("room"),
            "days": rnd((max(ts) - min(ts)) / 86400, "duration") if ts else 0.0}


# ========================================================================================== the water sensors' offset
# The water temperature sensors' absolute offset (like FlowZero for the flow sensor).
#
# The heat pump's service menu lets an installer shift each water sensor by −2…+2 °C ("Sensor setup"); a shift, or a
# sensor's own error, moves inlet and outlet together without changing their difference (the heat stays right) but puts
# every water temperature off: the house's emitter law, the water node, the COP tables and the refrigerant model then
# work on a water 1-2 K off (the developer's unit: inlet +1.5, outlet +2.0 in the menu; the readings ~2 K high, the
# emitter exponent fitted 1.4 instead of ~1.1, the plate condenser apparently heating the water above the condensing
# temperature).
#
# Two independent estimates of the offset (reading − true, K; positive: the readings are high):
# 1. circulation: compressor off, pump running, at least CIRC_AFTER_MIN after a stop, settled: the water passes the
#    unit unheated, so the exchanger sensor (TOP49 Main_Hex_Outlet_Temp, no menu offset) reads the same water as inlet
#    and outlet: offset = water reading − exchanger;
# 2. physics: running steadily at low output the plate condenser leaves the water at least APPROACH_MIN below the
#    condensing temperature (from the high pressure, TOP64, checked against the outdoor sensors at standstill): the
#    outlet reading above that bound is offset.
# The offset is used when circulation gives one (≥ CIRC_MIN_ROWS periods) and the physics bound does not contradict it
# (the corrected outlet at most APPROACH_TOL above its bound). The models then take every inlet/outlet reading minus
# the offset; the steering keeps the heat pump's own readings (the water target sent is the planned true one plus the
# offset). A day's estimate that differs by more than JUMP_K from the median of the stretch before it marks a change
# (someone changed the menu, or a sensor): the history before it keeps its own offset (_stretches).


_WC = CFG["water_cal"]
CIRC_AFTER_MIN = _WC["circ_after_min"]     # min after the compressor stopped before the water counts as unheated
CIRC_MIN_ROWS = _WC["circ_min_rows"]       # 5-minute periods of circulation for an estimate
STEADY_AFTER_MIN = _WC["steady_after_min"]   # min of unbroken heating before a row counts for the physics bound
DHW_MAX_KW = CFG["fit"]["dhw_max_kw"]      # kW: a row with more hot-water heat is skipped
STEADY_GAP_S = CFG["statistics"]["max_gap_s"]   # s: rows further apart than this do not belong to one run
APPROACH_MIN = _WC["approach_min_k"]       # K: the plate condenser's least approach at low output
APPROACH_TOL = _WC["approach_tol_k"]       # K: the corrected outlet may exceed that bound by this
JUMP_K = _WC["jump_k"]                     # K: a day's estimate this far from its stretch's median: a change
LOW_OUTPUT_RATIO = _WC["low_output_ratio"]  # low output for the physics bound: up to this × the Model's lowest Hz


def tsat_from(poly: dict | None):
    """The refrigerant's saturation temperature (°C) at p MPa absolute from the catalogue's polynomial in ln p
    (the catalogue: the Model's refrigerant), or None without one."""
    if not poly or not poly.get("coefficients"):
        return None
    sc, c = float(poly["scale"]), [float(x) for x in poly["coefficients"]]

    def tsat(p_mpa: float) -> float:
        u, v = math.log(p_mpa) / sc, 0.0
        for k in reversed(c):
            v = v * u + k
        return v
    return tsat


class WaterCal:
    """Daily estimates [(day start ts, offset K, n)] and the offset in use at a time."""

    def __init__(self) -> None:
        # the Model's refrigerant saturation curve (tsat_from); None: no bound
        self.tsat = None
        self.low_hz: tuple[float, float] | None = None   # (running from, low output up to) Hz: set_model_range
        self.days: list[tuple[float, float, int]] = []
        self.note = "no estimate yet (needs circulation with the compressor off and the exchanger sensor)"
        self.check: dict | None = None             # the physics bound of the last estimate

    def set_model_range(self, run_hz: float, lowest_hz: float | None) -> None:
        """The low-output band of the physics bound from the Model's range (coord.unit_live.run_hz / hz_range): from
        the running threshold up to LOW_OUTPUT_RATIO × its lowest frequency (J: 15.6-27.3 Hz); None: no bound."""
        self.low_hz = None if not lowest_hz else (float(run_hz), LOW_OUTPUT_RATIO * float(lowest_hz))

    # -------------------------------------------------------------------------------- estimation (5-minute rows)
    def _heats(self, r: dict) -> bool:
        """The compressor runs the whole row and the heat goes into the house (no tank run)."""
        return self.low_hz is not None and (r.get("f")
                                            or 0.0) >= self.low_hz[0] and (r.get("dhw") or 0) <= DHW_MAX_KW

    def estimate(self, rows: list[dict]) -> None:
        """From 5-minute rows (ts, f, flow, inlet, hex, lpm, hp_p (kPa gauge), dhw): per day the circulation estimate,
        checked against the physics bound over all the rows."""
        rr = sorted((r for r in rows if r.get("ts") is not None), key=lambda r: r["ts"])
        off_since = None
        per_day: dict[int, list[float]] = {}
        for r in rr:
            f = r.get("f")
            if f is None:
                off_since = None
                continue
            if f >= 1:
                off_since = None
                continue
            if off_since is None:
                off_since = r["ts"]
            if (r["ts"] - off_since) / 60.0 + 5.0 < CIRC_AFTER_MIN:
                continue
            if (any(r.get(k) is None for k in ("flow", "inlet", "hex"))
                or (r.get("lpm") or 0) < CFG["house"]["water_pump_min_lpm"] or (r.get("dhw") or 0) > DHW_MAX_KW):
                continue
            per_day.setdefault(int(r["ts"] // 86400), []).append(0.5 * (r["flow"] + r["inlet"]) - r["hex"])
        est = [(d * 86400.0, _st.median(v), len(v)) for d, v in sorted(per_day.items()) if len(v) >= 2]
        if sum(n for _, _, n in est) < CIRC_MIN_ROWS:
            self.note = (f"too little circulation with the compressor off ({sum(n for _, _, n in est)} periods of 5 "
                         f"min, "
                         f"{CIRC_MIN_ROWS} needed)")
            return
        # the physics bound: at low output the corrected outlet must stay below the condensing temperature
        # (steady heating only: STEADY_AFTER_MIN after a start or a tank run, and still heating in the next row)
        slack, since, last = [], None, 0.0
        for k, r in enumerate(rr):
            nxt = rr[k + 1] if k + 1 < len(rr) else None
            f, p = r.get("f"), r.get("hp_p")
            if not self._heats(r):
                since = None
                continue
            if since is None or r["ts"] - last > STEADY_GAP_S:
                since = r["ts"]
            last = r["ts"]
            if (last - since < STEADY_AFTER_MIN * 60 or nxt is None or not self._heats(nxt)
                or nxt["ts"] - last > STEADY_GAP_S):
                continue
            if (self.tsat is None or self.low_hz is None or f is None or not (self.low_hz[0] <= f <= self.low_hz[1])
                    or p is None or r.get("flow") is None
                    or (r.get("dhw") or 0) > DHW_MAX_KW):
                continue
            tc = self.tsat(p / 1000.0 + P_ATM_MPA)
            off = self._at(est, r["ts"])
            slack.append((r["flow"] - off) - (tc - APPROACH_MIN))
        if len(slack) >= CIRC_MIN_ROWS:              # fewer: nothing to judge by, the estimate is used
            slack.sort()
            p90 = slack[int(_WC["check_pct"] * (len(slack) - 1))]
            self.check = {"periods": len(slack), "outlet_over_bound_p90_k": rnd(p90, "temperature"),
                          "ok": p90 <= APPROACH_TOL}
            if p90 > APPROACH_TOL:
                self.note = (f"estimate {est[-1][1]:+.2f} K not used: with it the outlet would still be {p90:.1f} K "
                             f"above "
                             f"what the condenser can give (check the high-pressure and exchanger sensors)")
                self.days = []
                return
        else:
            self.check = {"periods": len(slack), "ok": None}
        self.days = est
        jumps = self._stretches(est)[1:]
        self.note = (f"water readings {est[-1][1]:+.2f} K against the exchanger sensor ({sum(n for _, _, n in est)} "
                     f"periods "
                     f"of circulation over {len(est)} days)" + (f"; a change on {len(jumps)} day(s)" if jumps else ""))

    # -------------------------------------------------------------------------------- use
    @staticmethod
    def _stretches(est: list) -> list[tuple[int, int]]:
        """The daily estimates split where the offset changed: [(first, last index)]. A day more than JUMP_K from the
        median of the stretch so far starts a new one (#71: a change late in a day leaves that day's estimate half
        way; against the stretch, not the day before, the next day still shows the step)."""
        out, start = [], 0
        for i in range(1, len(est)):
            if abs(est[i][1] - _st.median(e[1] for e in est[start:i])) > JUMP_K:
                out.append((start, i - 1))
                start = i
        if est:
            out.append((start, len(est) - 1))
        return out

    @staticmethod
    def _at(est: list, ts: float) -> float:
        if not est:
            return 0.0
        days = [e[0] for e in est]
        i = bisect.bisect_right(days, ts) - 1
        if i < 0:
            return est[0][1]                      # before the first estimate: held back (unless a change was seen)
        # a change is a step; within a stretch without one the estimates are averaged
        j, k = next(s for s in WaterCal._stretches(est) if s[0] <= i <= s[1])
        return _st.median(e[1] for e in est[j:k + 1])

    def offset(self, ts: float) -> float:
        """K to subtract from an inlet or outlet reading at ts (0 without an estimate)."""
        return self._at(self.days, ts)

    def correct_rows(self, rows: list[dict], keys=("flow", "inlet", "flow_min")) -> int:
        """Subtract the offset from the water readings of history rows (in place). Returns rows changed."""
        if not self.days:
            return 0
        n = 0
        days, by_day = [d[0] for d in self.days], {}   # the offset is one value per estimated day
        for r in rows:
            ts = r.get("ts")
            if ts is None or r.get("meter"):         # the heat meter's water: the truth, not corrected
                continue
            i = bisect.bisect_right(days, ts)
            o = by_day.get(i)
            if o is None:
                o = by_day[i] = self.offset(ts)
            if o == 0.0:
                continue
            for k in keys:
                if r.get(k) is not None:
                    r[k] = r[k] - o
            n += 1
        return n

    def info(self, now: float) -> dict:
        return {"offset_k": rnd(self.offset(now), "temperature") if self.days else None, "note": self.note,
                "physics_check": self.check,
                "days": [(round(d), rnd(o, "temperature"), n) for d, o, n in self.days[-14:]],
                "advice": self.advice(now)}

    def advice(self, now: float) -> str | None:
        """What to change in the heat pump's menu (Service setup → Sensor setup), in its 0.5 K steps, keeping ΔT."""
        if not self.days:
            return None
        o = self.offset(now)
        if abs(o) < 0.5:
            return None
        step = round(o * 2) / 2
        return (f"inlet and outlet read {o:+.1f} K against the exchanger sensor: in the heat pump's maintenance menu "
                f"(Back + Confirm + Right, 5 s → Sensor setup) lower both the inlet's and the outlet's offset by "
                f"{step:.1f} K "
                f"(the same amount, so ΔT and the heat stay right); it changes the heat pump's own control, so "
                f"afterwards "
                f"press Fit now and Apply")


def correct_history_rows(rows: list[dict], flow_zero: FlowZero | None, watercal: WaterCal | None, *,
                         house_since: float | None = None) -> dict:
    """THE correction of history rows (in place), used by every path (the fits, the unit calibration, the live
    comparison): the flow sensor's zero on the flow and the flow-based heat (rows marked q_house at or after house_since
    were recorded with the corrected flow already and keep their heat), then the water sensors' offset of each row's
    own day on the outlet, the inlet and the lowest outlet. watercal None: the water temperatures are left as read
    (*Correct the water temperatures* off, or rows WaterCal is still to be estimated from); flow_zero None: the flow
    part was done already (the second stage of those rows). Seed the flow zero from every row set first
    (seed_history). Returns {"flow": rows corrected, "water": rows corrected}."""
    n_flow = correct_rows(rows, flow_zero, house_since) if flow_zero is not None else 0
    n_water = watercal.correct_rows(rows) if watercal is not None else 0
    return {"flow": n_flow, "water": n_water}


# ========================================================================================== the recorder's statistics
# Read hourly long-term statistics from the recorder.


FIVE_MIN_DAYS = CFG["statistics"]["five_min_days"]   # 5-minute statistics fetched (the recorder keeps ~10 days)
READ_TOGETHER = CFG["statistics"]["read_together"]   # sensors read at a time
HEATER_MIN_H = CFG["statistics"]["heater_min_h"]     # heater hours rose by more than this: the backup heater ran
POWER_SOURCES = {SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_TANK_ELEC, _hm.SRC_M_HEAT}
# wind, sun ("irr") and humidity ("rh") come only from Open-Meteo's history (weather_history.apply), "out" first from it
ROW_KEYS = {SRC_ROOM: "room", SRC_OUTDOOR: "out",
            SRC_HEAT: "q", SRC_ELEC: "pel", SRC_DHW: "dhw", SRC_OUTLET: "flow", SRC_FREQ: "f", SRC_INLET: "inlet",
            SRC_HEATER_H: "hh",
            SRC_OUT_HP: "hp_out", SRC_BOILER_HEAT: "boiler", SRC_BOILER_ACTIVE: "bact",
            SRC_HP_PRESSURE: "hp_p", SRC_PUMP: "lpm", SRC_PUMP_SPEED: "prpm", **_hm.ROW_KEYS}   # + the heat meter's
FIT_KEYS = set(ROW_KEYS)                         # the house/heat pump fit's sources (fetch_rows)
ROW_KEYS.update({SRC_PIPE: "pipe", SRC_HEX_OUT: "hex", SRC_DISCHARGE: "dis", SRC_INSIDE_PIPE: "ipipe",
                 SRC_EVA_OUT: "eva", SRC_IPM: "ipm", SRC_FAN: "fan",
                 # the hot-water tank (ADR-0012): its temperature, target and reheat delta, for the tank model
                 SRC_TANK_TEMP: "tank", SRC_TANK_TARGET: "tank_set", SRC_TANK_DELTA: "tank_delta",
                 SRC_TANK_ELEC: "dhw_pel",
                 SRC_VALVE: "valve"})   # the 3-way valve (TOP20, 1 = hot water) where it has statistics
# fetch_rows_5min_tank: with the compressor frequency (TOP8) and the hot-water electricity (TOP41) a run as measured
TANK_KEYS = (SRC_TANK_TEMP, SRC_TANK_TARGET, SRC_TANK_DELTA, SRC_TANK_ELEC, SRC_DHW, SRC_FREQ, SRC_OUTDOOR)


def source_kind(hass, entity_id: str) -> tuple[str, float]:
    """('power', factor to kW) for W/kW sensors, ('energy', factor to kWh) for Wh/kWh meters (S0)."""
    st = hass.states.get(entity_id)
    return unit_kind(st.attributes.get("unit_of_measurement") if st else None)


class RecorderUnreadable(Exception):
    """A part of Home Assistant's Recorder database cannot be read (e.g. sqlite3 "database disk image is malformed")
    and no recent stretch of a needed sensor reads either: the fit stops and the last applied model stays (issue #8)."""

    def __init__(self, entity_id: str, start, end, err: Exception) -> None:
        self.entity_id, self.start, self.end, self.err = entity_id, start, end, err
        super().__init__(
            f"the Recorder database cannot be read for {entity_id} between {_day(start)} and {_day(end)} ({err}). "
            "Home Assistant's Recorder database may need a repair; the last applied model stays")


def _day(t) -> str:
    return t.strftime("%Y-%m-%d %H:%M") if isinstance(t, datetime) else str(t)


def _db_error(err: BaseException) -> bool:
    """A database read error (sqlite3, or SQLAlchemy wrapping one), not a programming error."""
    import sqlite3
    e: BaseException | None = err
    for _ in range(4):
        if e is None:
            return False
        if isinstance(e, sqlite3.DatabaseError) or type(e).__name__ in ("DatabaseError", "OperationalError",
                                                                          "DataError", "InterfaceError"):
            return True
        e = getattr(e, "orig", None) or e.__cause__
    return False


# the shortest recent stretch tried for a sensor whose older statistics cannot be read
_MIN_SPAN = {"5minute": timedelta(hours=1), "hour": timedelta(days=1), "day": timedelta(days=7)}


async def _read_stats(hass, start, end, ids: set, period: str, report: list | None) -> dict:
    """statistics_during_period, robust to a damaged part of the Recorder database (issue #8): when the one read
    fails with a database error, every sensor is read on its own; a sensor that fails is read again over ever
    shorter recent stretches (half the window each time) and its readable start goes into report
    ({"entity", "start", "end", "readable_from", "error"}). No readable stretch at all: RecorderUnreadable."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period
    rec = get_instance(hass)
    types = {"mean", "min", "max", "change"}

    async def read(a, b, eids):
        return await rec.async_add_executor_job(statistics_during_period, hass, a, b, set(eids), period, None, types)

    try:
        return await read(start, end, ids)
    except Exception as err:  # noqa: BLE001 - only database errors are handled; the rest is raised
        if not _db_error(err):
            raise
        _LOGGER.warning("Recorder: statistics %s–%s could not be read (%s); reading each sensor on its own",
                        _day(start), _day(end), err)
    out: dict = {}
    for eid in sorted(ids):
        try:
            out.update(await read(start, end, [eid]))
            continue
        except Exception as err:  # noqa: BLE001
            if not _db_error(err):
                raise
            first = err
        span, got = (end - start) / 2, None
        while span >= _MIN_SPAN.get(period, timedelta(days=1)):
            try:
                got = await read(end - span, end, [eid])
                break
            except Exception as err:  # noqa: BLE001
                if not _db_error(err):
                    raise
                span /= 2
        if got is None:
            raise RecorderUnreadable(eid, start, end, first) from first
        out.update(got)
        _LOGGER.warning("Recorder: %s cannot be read before %s (%s); only the period after it is used",
                        eid, _day(end - span), first)
        if report is not None:
            report.append({"entity": eid, "start": start, "end": end, "readable_from": end - span, "error": str(first)})
    return out


def unreadable_note(report: list | None) -> str:
    """The fit message's note for sensors whose older Recorder statistics could not be read: which, and from when the
    fit used the history ("" when none). Such a fit is not applied automatically (fit_run._fit_finish)."""
    if not report:
        return ""
    ents = sorted({x["entity"] for x in report})
    since = max(x["readable_from"] for x in report)
    return (f"Recorder database partly unreadable ({', '.join(ents)}): fitted only from {_day(since)} on; "
            "check the result and use it with *Use the learned values*; Home Assistant's Recorder database may need a "
            "repair")


async def _fetch(hass, sources: dict, keys, start, end, period: str,
                 report: list | None = None, fill: tuple = ()) -> tuple[list[dict], list[str]]:
    """Rows per period from the Recorder's statistics. A sensor whose older statistics cannot be read (report: see
    _read_stats) shortens the whole result to where every sensor reads: a missing value there is never taken as off
    (e.g. the boiler's activity), the period simply is not used. The sensors are read READ_TOGETHER at a time, each
    group into the rows before the next (400 days of 25 sensors at once took 150 MB, #141), and the rows are built in
    the executor (#80: they held Home Assistant's event loop for seconds on small hardware). fill: fields every row
    has (None)."""
    ids = {k: v for k, v in sources.items() if v and k in keys}
    legacy = ids.get(SRC_HEAT) == HOUSE_HEAT_POWER_ENTITY       # the house heat before its own sensor existed
    built = _Rows(period, {key: _unit(hass, key, eid) for key, eid in ids.items()})
    rep: list = []
    entities = list(dict.fromkeys(ids.values()))
    for i in range(0, len(entities), READ_TOGETHER):
        some = entities[i:i + READ_TOGETHER]
        with_old = legacy and HOUSE_HEAT_POWER_ENTITY in some
        stats = await _read_stats(hass, start, end, {*some, HEAT_POWER_ENTITY} if with_old else set(some), period, rep)
        await hass.async_add_executor_job(built.add, stats, {k: e for k, e in ids.items() if e in some}, with_old)
        del stats
    if rep and report is not None:
        report.extend(rep)
    since = max((_seconds(x["readable_from"]) for x in rep), default=None)
    return await hass.async_add_executor_job(built.finish, ids, since, fill)


def _unit(hass, key: str, entity_id: str) -> tuple[str, float | None]:
    """(kind, factor) of a source's statistics, a factor None: a unit that cannot be used. It needs Home Assistant's
    states: on the event loop."""
    if key in POWER_SOURCES:
        return source_kind(hass, entity_id)
    if key == _hm.SRC_M_FLOW:                          # the heat meter's flow: l/min (from l/h, m³/h, ...)
        st = hass.states.get(entity_id)
        return "power", _hm.flow_factor(st.attributes.get("unit_of_measurement") if st else None)
    return "power", 1.0


def _low(r: dict) -> float | None:
    return None if r.get("min") is None else float(r["min"])


def _high(r: dict) -> float | None:
    return None if r.get("max") is None else float(r["max"])


def _span(r: dict) -> float | None:
    low, high = _low(r), _high(r)
    return None if low is None or high is None else high - low


# what a row takes from a source besides its mean: {source: {field: from the statistic}}
_MORE = {SRC_FREQ: {"fmin": _low, "fmax": _high},       # they tell whether it ran all period
         SRC_OUTLET: {"flow_min": _low},                # a defrost pulls it below the inlet
         SRC_HEATER_H: {"heater": lambda r: (_span(r) or 0.0) > HEATER_MIN_H},       # hours went up: the heater ran
         SRC_OUT_HP: {"hp_jump": _span},                # it moved: the alternative sensor switched, or a defrost
         SRC_PUMP_SPEED: {"prpm_max": _high},           # 0: the pump stood still all period, the flow sensor's zero
         SRC_HP_PRESSURE: {"hp_p_min": _low},           # a defrost or a stop pulls it down
         SRC_TANK_TEMP: {"tank_rng": _span},            # a reheat (or a tap) moves it
         SRC_VALVE: {"valve_max": _high}}               # on the tank at any time in the period


class _Rows:
    """The Recorder's statistics as rows per period (_fetch; no Home Assistant here): add() per group of sensors, then
    finish() once."""

    def __init__(self, period: str, units: dict) -> None:
        """units: {source: _unit()}."""
        self.period_h = {"5minute": 1 / 12, "hour": 1.0, "day": 24.0}.get(period, 1.0)
        self.units = units
        self.by_ts: dict[int, dict] = {}
        self.last: dict[str, float] = {}               # per sensor its last statistic

    def add(self, stats: dict, ids: dict, legacy: bool = False) -> None:
        """The statistics of these sources ({source: sensor})."""
        if legacy:
            stats = {**stats, HOUSE_HEAT_POWER_ENTITY: house_heat_stats(stats.get(HOUSE_HEAT_POWER_ENTITY) or [],
                                                                        stats.get(HEAT_POWER_ENTITY) or [])}
        for key, eid in ids.items():
            rows = stats.get(eid) or []
            if rows:
                self.last[eid] = max(_start_ts(r) for r in rows)
            kind, factor = self.units[key]
            if factor is None:
                continue
            name, more = ROW_KEYS[key], _MORE.get(key, {})
            for r in rows:
                d = self.by_ts.setdefault(int(_start_ts(r)), {})
                if kind == "energy":                   # S0 / energy meter: change per period → kW
                    change = r.get("change")
                    if change is not None and float(change) >= 0:
                        d[name] = float(change) * factor / self.period_h
                    continue
                m = r.get("mean")
                if key == SRC_BOILER_ACTIVE and r.get("max") is not None:    # any activity in the period counts
                    m = r["max"]
                if m is not None:
                    d[name] = float(m) * factor
                for field, take in more.items():
                    d[field] = take(r)

    def finish(self, ids: dict, since: float | None, fill: tuple) -> tuple[list[dict], list[str]]:
        """(the rows from since on, the sensors without statistics there). The rows are moved out of here."""
        missing = [eid for key, eid in ids.items()
                   if self.units[key][1] is None or eid not in self.last
                   or (since is not None and self.last[eid] < since)]
        names = dict.fromkeys([*(ROW_KEYS[k] for k in ids),
                               *(f for k, more in _MORE.items() if k in ids for f in more), *fill])
        rows = []
        for ts in sorted(self.by_ts):
            d = self.by_ts.pop(ts)
            if since is None or ts >= since:
                rows.append({"ts": ts, **{name: d.get(name) for name in names}})
        return rows, missing


def _seconds(t) -> float:
    return t.timestamp() if isinstance(t, datetime) else float(t)


def _start_ts(r: dict) -> float:
    return _seconds(r.get("start"))


def house_heat_stats(house: list[dict], heat: list[dict]) -> list[dict]:
    """The House heat power's statistics, completed before its first one by the Heat power's: until 0.28 that sensor
    held the heat into the house (0 while heating the tank), the same meaning; from the House heat power's first
    statistic on (the update) only its own count."""
    first = min((_start_ts(r) for r in house), default=None)
    old = [r for r in heat if first is None or _start_ts(r) < first]
    return sorted(old + list(house), key=_start_ts)


async def fetch_rows(hass, sources: dict, days: int, report: list | None = None) -> tuple[list[dict], list[str]]:
    """Hourly rows for the fit, plus the list of sources that have no statistics (report: sensors whose older
    statistics could not be read, see _read_stats)."""
    from homeassistant.util import dt as dt_util
    end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    rows, missing = await _fetch(hass, sources, FIT_KEYS, end - timedelta(days=int(days)), end, "hour", report,
                                 tuple(ROW_KEYS.values()))
    return rows, missing


async def fetch_rows_5min_house(hass, sources: dict, days: float, house_heat: str | None = None,
                                ratio: float = 1.0) -> list[dict]:
    """5-minute rows (short-term statistics, all there are in `days`) for the drop after the heat stops: room,
    outdoor, wind, sun, heat, the planned boiler heat. With house_heat (an entity) its heat is used where it was
    recorded, the source's heat × ratio before that (as the hourly fit does)."""
    from homeassistant.util import dt as dt_util
    end = dt_util.utcnow()
    end = end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)
    start = end - timedelta(days=days)
    rows, _ = await _fetch(hass, sources, {SRC_ROOM, SRC_OUTDOOR, SRC_HEAT, SRC_BOILER_HEAT,
                                           SRC_OUTLET, SRC_INLET, SRC_FREQ, SRC_DHW, SRC_BOILER_ACTIVE, SRC_PUMP,
                                           SRC_PUMP_SPEED, *_hm.METER_SOURCES},
                           start, end, "5minute")
    for r in rows:
        for k in ("room", "out", "wind", "irr", "q", "boiler", "flow", "inlet", "flow_min", "f", "dhw", "bact"):
            r.setdefault(k, None)
        if r["q"] is not None and house_heat:
            r["q"] *= ratio
    if house_heat:
        net, _ = await _fetch(hass, {**sources, SRC_HEAT: house_heat}, {SRC_HEAT}, start, end, "5minute")
        nq = {r["ts"]: r.get("q") for r in net}
        for r in rows:
            if nq.get(r["ts"]) is not None:
                r["q"] = nq[r["ts"]]
                r["q_house"] = True                       # the integration's own heat power (correct_rows)
    return rows


async def fetch_rows_5min(hass, sources: dict, report: list | None = None) -> list[dict]:
    """5-minute rows (short-term statistics, kept ~10 days) for the start-up profile."""
    from homeassistant.util import dt as dt_util
    if not sources.get(SRC_FREQ):
        return []
    end = dt_util.utcnow()
    end = end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)
    rows, _ = await _fetch(hass, sources, {SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_FREQ, SRC_HP_PRESSURE, SRC_PUMP,
                                           SRC_PUMP_SPEED,
                                           SRC_OUTLET, SRC_INLET, SRC_HEX_OUT, SRC_OUTDOOR, *_hm.METER_SOURCES},
                           end - timedelta(days=FIVE_MIN_DAYS), end, "5minute", report)
    return rows


async def fetch_rows_5min_tank(hass, sources: dict, days: float) -> list[dict]:
    """5-minute rows (short-term statistics, all there are in `days`) for the tank model (models/tank_model.py): ts,
    tank (°C, TOP10), tank_set (the Tank target), tank_delta, dhw (kW of hot-water heat, TOP40), dhw_pel (kW of
    hot-water electricity, TOP41), f (the compressor frequency, TOP8), out and mode (the run mode's state in the
    period's middle, from the state history: it has no statistics). [] without the tank temperature."""
    from homeassistant.util import dt as dt_util
    if not sources.get(SRC_TANK_TEMP):
        return []
    end = dt_util.utcnow()
    end = end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)
    rows, _ = await _fetch(hass, sources, set(TANK_KEYS), end - timedelta(days=days), end, "5minute")
    states = await fetch_states(hass, sources.get(SRC_TANK_RUN_MODE), end - timedelta(days=days + 30), end)
    i, cur = 0, None
    for r in rows:
        for k in ("tank", "tank_set", "tank_delta", "dhw", "dhw_pel", "f", "out"):
            r.setdefault(k, None)
        while i < len(states) and states[i][0] <= r["ts"] + ROW_S / 2:
            cur, i = states[i][1], i + 1
        r["mode"] = cur
    return rows


async def fetch_states(hass, entity_id: str | None, start, end) -> list[tuple[float, str]]:
    """[(ts, state), ...] of an entity from the recorder's state history (for states without statistics, like a
    mode), the state at start first; [] without the entity or when the recorder cannot be read."""
    if not entity_id:
        return []
    try:
        from functools import partial
        from homeassistant.components.recorder import get_instance, history
        rec = get_instance(hass)
        res = await rec.async_add_executor_job(partial(history.get_significant_states, hass, start, end, [entity_id],
                                                       None, True, False, False, False))
    except Exception as err:  # noqa: BLE001 - the runs are then learned without their mode
        _LOGGER.warning("State history of %s not read: %s", entity_id, err)
        return []
    out = []
    for st in (res or {}).get(entity_id, []):
        t = getattr(st, "last_updated", None) or getattr(st, "last_changed", None)
        if t is not None:
            out.append((t.timestamp(), str(st.state)))
    return sorted(out)


# ================================================================================ 5-minute rows for the measured saving
# The measured saving (history/saving.py) reads per day 5-minute rows in these fields (lists, ts the slot's end) from
# the recorder's 5-minute statistics (kept purge_keep_days, default 10): HeishaOpt keeps no history file of its own.
_S = CFG["statistics"]
# tank, tank_delta, dhw_pel: the hot-water tank (ADR-0012 stage 3): its temperature (TOP10), the reheat delta (TOP22)
# and a run's electricity (TOP41); None without those sources
FIELDS = ["ts", "room", "out", "wind", "irr", "heat", "elec", "dhw", "rh", "boiler", "bact", "tank", "tank_delta",
          "dhw_pel"]
MAX_GAP_S = _S["max_gap_s"]   # a longer gap between samples is not integrated (HA was down)
DHW_ON_KW = CFG["statistics"]["dhw_on_kw"]   # kW of hot-water heat in a 5-minute slot: the slot counts as hot water


async def fetch_saving_rows(hass, sources: dict, start, end, house_heat: str | None = None,
                            weather=None) -> list[list]:
    """The measured saving's 5-minute rows (FIELDS) between start and end (datetimes) from the recorder: the room,
    the outdoor temperature, wind, sun, the house heat (house_heat: the integration's own house heat sensor), the heat
    pump's electricity, hot water (1 while the tank is heated), humidity, a second heat source's heat and activity, and
    the tank's temperature, reheat delta and run electricity (where sourced).
    weather (history/weather_history.WeatherHistory): Open-Meteo's outdoor temperature, wind, sun and humidity where it
    covers the rows (the only source of wind, sun and humidity); elsewhere the heat pump's outdoor sensor."""
    keys = {SRC_ROOM, SRC_OUTDOOR, SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_BOILER_HEAT, SRC_BOILER_ACTIVE, SRC_TANK_TEMP,
            SRC_TANK_DELTA, SRC_TANK_ELEC}
    rows, _ = await _fetch(hass, {**sources, **({SRC_HEAT: house_heat} if house_heat else {})}, keys, start, end,
                           "5minute")
    if weather is not None:
        weather.apply(rows, ROW_S)
    out = []
    for r in rows:
        dhw = r.get("dhw")
        out.append([r["ts"] + ROW_S, r.get("room"), r.get("out"), r.get("wind"), r.get("irr"), r.get("q"), r.get("pel"),
                    None if dhw is None else (1.0 if dhw > DHW_ON_KW else 0.0), r.get("rh"), r.get("boiler"),
                    r.get("bact"), r.get("tank"), r.get("tank_delta"), r.get("dhw_pel")])
    return out


COUNTER_MAX_GAP_S = MAX_GAP_S    # a longer gap between samples is not integrated (HA was down)


class HeatCounters:
    """Energy counters (kWh, only ever increasing) from the signed heat power: heat delivered (the positive part:
    heating and hot water) and heat removed (the negative part), split into cooling (the compressor running, not
    defrosting) and defrost (the defrost state on). Negative heat with the compressor off and no defrost (a few
    watts of circulation through a cold unit) is counted in neither. Each sample's power is held until the next."""

    def __init__(self, delivered: float = 0.0, cooling: float = 0.0, defrost: float = 0.0, house: float = 0.0,
                 hot_water: float = 0.0) -> None:
        self.delivered, self.cooling, self.defrost = delivered, cooling, defrost
        self.house, self.hot_water = house, hot_water      # delivered = house + hot water (from 0.28 on)
        self._last: tuple[float, float, str | None, bool] | None = None   # (ts, kW, where a negative part goes, tank)

    def sample(self, now: float, heat_kw: float | None, running: bool, defrosting: bool, tank: bool = False) -> None:
        if self._last is not None:
            t0, kw, sink, to_tank = self._last
            dt = now - t0
            if 0 < dt <= COUNTER_MAX_GAP_S:
                kwh = kw * dt / 3600.0
                if kwh > 0:
                    self.delivered += kwh
                    if to_tank:
                        self.hot_water += kwh
                    else:
                        self.house += kwh
                elif kwh < 0 and sink == "defrost":
                    self.defrost -= kwh
                elif kwh < 0 and sink == "cooling":
                    self.cooling -= kwh
        if heat_kw is None:
            self._last = None
            return
        self._last = (now, heat_kw, "defrost" if defrosting else ("cooling" if running else None), tank)

    def to_list(self) -> list[float]:
        return [rnd(self.delivered, "energy_kwh"), rnd(self.cooling, "energy_kwh"), rnd(self.defrost, "energy_kwh"),
                rnd(self.house, "energy_kwh"),
                rnd(self.hot_water, "energy_kwh")]

    @classmethod
    def from_list(cls, v) -> "HeatCounters":
        try:
            vals = [float(x) for x in v]
            if len(vals) not in (3, 5):                # 3: before the house / hot water split (they start at 0)
                raise ValueError(vals)
            return cls(*(max(0.0, x) for x in vals))
        except (TypeError, ValueError):
            return cls()
