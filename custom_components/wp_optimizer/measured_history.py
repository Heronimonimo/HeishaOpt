"""The measured history and its corrections: one place where every reading of the water side is made right before a
model sees it, live or from the recorder.

Sections:
- the pump and the circuit (the water side's own physics: pump electricity, pressure drop);
- the flow sensor's zero (FlowZero) and the water sensors' absolute offset (WaterCal), and correct_history_rows: the
  one correction every path uses (the fits, the unit calibration, the live comparison): the flow sensor's zero on the
  flow and the flow-based heat, and the water offset OF EACH DAY on the outlet, the inlet and the lowest outlet;
- the recorder's statistics (hourly and 5-minute rows; Home Assistant is imported only when they are fetched, so the
  rest runs without it, e.g. in the model build);
- the integration's own 5-minute history (ModelHistory), kept apart from the recorder (which may keep only days);
- the heat counters (HeatCounters): heat delivered, and heat removed by cooling and by defrost."""
from __future__ import annotations

import bisect
import statistics as _st
from datetime import datetime, timedelta

from .config import CFG
from .power import unit_kind
from .const import (SRC_BOILER_ACTIVE, SRC_BOILER_HEAT, SRC_DHW, SRC_ELEC, SRC_FREQ, SRC_HEAT, SRC_INLET, SRC_IRR, SRC_OUTDOOR,
                    SRC_HEATER_H, SRC_HP_PRESSURE, SRC_OUT_HP, SRC_OUTLET, SRC_ROOM, SRC_WIND, SRC_HUMIDITY, SRC_PUMP,
                    SRC_PUMP_SPEED, SRC_PIPE, SRC_HEX_OUT, SRC_DISCHARGE, SRC_INSIDE_PIPE, SRC_EVA_OUT, SRC_IPM, SRC_FAN)

HEAT_POWER_ENTITY = "sensor.wpo_heat_power"   # the integration's own Heat power: all heat into the water incl. the tank
# (flow × ΔT, corrected; sensor.py). Until 0.28 it held the heat into the house only (0 while heating the tank).
HOUSE_HEAT_POWER_ENTITY = "sensor.wpo_house_heat_power"   # the House heat power: into the house only (the house fits);
# its statistics are completed before they begin from HEAT_POWER_ENTITY, which then had this meaning (_fetch)


# ========================================================================================== the pump and the circuit
# The water side between the heat pump and the house: the pump and the circuit's resistance. Separate from the
# refrigerant model (the machine, refrigerant.py) because it changes with the house: thermostatic valves, pump settings,
# the fancoils in cooling, our own pump steering.
#
# Pressure drop Δp = Δp_internal(Q) + k_ext·Q²: the heat pump's own part from the service manual (12 kPa at 14.3 l/min
# on the 5 kW J, 22 at 20.1 on the 7, 32 at 25.8 on the 9: Δp ≈ 12·(Q/14.3)^1.85 kPa), the circuit's part learned.
# The pump's electricity on the developer's unit, measured with the compressor off: 5.3 W + 1.98 W·(rpm/1000)³ at
# l/min = −3.15 + 10.31·rpm/1000 (the radiator circuit; 28 W at ~2000 rpm).

PUMP_BASE_KW = 0.0053      # the pump's electronics while running
PUMP_K3 = 1.98e-3          # kW per (rpm/1000)³ on the radiator circuit
FLOW_A, FLOW_B = -3.15, 10.31   # l/min = a + b·rpm/1000 on the radiator circuit
DP_INT = (12.0, 14.3, 1.85)     # kPa at l/min, exponent: the heat pump's internal pressure drop (5 kW J)


def rpm_of_flow(lpm: float) -> float:
    return max(0.0, (lpm - FLOW_A) / FLOW_B * 1000.0)


def pump_kw(lpm: float) -> float:
    """The pump's electricity at a flow on the current circuit (0 when not pumping)."""
    if lpm <= 0.5:
        return 0.0
    return PUMP_BASE_KW + PUMP_K3 * (rpm_of_flow(lpm) / 1000.0) ** 3


def dp_internal_kpa(lpm: float) -> float:
    """The heat pump's own pressure drop (service manual) at a flow."""
    dp, q0, n = DP_INT
    return dp * (max(0.0, lpm) / q0) ** n


# ------------------------------------------------------------------------------------------ the flow sensor's zero
# HeishaMon's flow sensor (a vortex sensor; ±0.3–0.5 l/min by spec) can read a creeping zero offset: on the developer's
# unit it read 0.13 l/min with the pump off for years, then crept to 1.56 l/min over three months (Dec 2023 – Mar
# 2024, reset on 13 March) and again from July 2026 (0.85–0.95 l/min in December), flow and heat reading 5–8 % high.
# A vortex sensor cannot sense below ~2 l/min, so a reading with the pump off is an electrical zero shift, which
# shifts the whole range: corrected flow = (measured − (zero − ZERO_OK)) × gain, the zero measured at every pump stop.
ZERO_OK = 0.13           # l/min: the sensor's healthy reading with the pump off
SETTLE_S = 60.0          # s after the pump stops before its zero counts
STALE_S = 7 * 86400.0    # s: no zero measurement for this long → stale (the last one is held)
ALERT_LPM = 0.4          # l/min of offset: worth checking the sensor's connector / the filter


class FlowZero:
    """Tracks the flow sensor's zero from the moments the pump is off (compressor off too) and corrects the flow.
    Each pump stop of at least SETTLE_S gives one zero (the median of its settled samples); between stops the offset
    is interpolated linearly in time (it creeps), after the last one it is held."""

    def __init__(self, gain: float = 1.0):
        self.gain = gain
        self.events: list[tuple[float, float]] = []    # (time, zero reading l/min)
        self._stop_ts: float | None = None
        self._samples: list[float] = []

    def sample(self, ts: float, flow: float | None, pump_rpm: float | None, compressor_hz: float | None) -> None:
        """Feed a live reading. Pump off (0 rpm) and compressor off: a zero sample once settled."""
        off = pump_rpm is not None and pump_rpm < 1 and (compressor_hz or 0) < 1
        if off and flow is not None:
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

    def add_event(self, ts: float, zero: float) -> None:
        self.events.append((ts, zero))
        self.events.sort()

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
            i = bisect.bisect_right([e[0] for e in ev], ts)
            (t0, z0), (t1, z1) = ev[i - 1], ev[i]
            z = z0 + (z1 - z0) * (ts - t0) / max(1e-9, t1 - t0)
        return max(0.0, z - ZERO_OK)

    def uncertain(self, ts: float, gap_s: float = 7 * 86400.0, lpm: float = 0.3) -> bool:
        """The zero at ts is not known well: no measurement within gap_s, and an offset around it (a neighbour above
        lpm, or the two neighbours differ by more): then the flow-based heat of that time should not be trusted."""
        if not self.events:
            return False
        ts_list = [e[0] for e in self.events]
        i = bisect.bisect_left(ts_list, ts)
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
        return {"zero_offset_lpm": round(off, 3), "last_zero": self.events[-1][0] if self.events else None,
                "stale": self.stale(now), "check_sensor": off > ALERT_LPM, "gain": self.gain}


def zeros_from_hours(rows: list[dict]) -> list[tuple[float, float]]:
    """Zero events from history: hours (or 5-minute periods) with the pump fully off (max rpm 0) and the compressor
    off; rows need ts, lpm, rpm_max, hz_max. One event per period, its median flow."""
    return [(r["ts"], r["lpm"]) for r in rows
            if r.get("lpm") is not None and r.get("rpm_max") is not None and r["rpm_max"] < 1 and (r.get("hz_max") or 0) < 1]


def seed_from_rows(fz: FlowZero, rows: list[dict], min_gap_s: float = 3600.0) -> int:
    """Add zero events from history rows (pump fully off: prpm_max < 1, compressor off: fmax < 1, a flow reading),
    skipping any within min_gap_s of an event already known (the live ones). Returns how many were added."""
    have = [t for t, _ in fz.events]
    added = 0
    for ts, z in zeros_from_hours([{"ts": r.get("ts"), "lpm": r.get("lpm"), "rpm_max": r.get("prpm_max"),
                                    "hz_max": r.get("fmax")} for r in rows if r.get("ts") is not None]):
        if any(abs(ts - t) < min_gap_s for t in have):
            continue
        fz.add_event(ts, z)
        have.append(ts)
        added += 1
    return added


def correct_rows(rows: list[dict], fz: FlowZero, skip_net_since: float | None = None) -> int:
    """Correct the pump flow (lpm) and the flow-based heat (q = flow × cp × ΔT, HeishaMon's and the net heat) of
    history rows for the flow sensor's zero offset. Rows marked q_net (the integration's own net heat) at or after
    skip_net_since were recorded with the corrected flow already and keep their heat. Returns rows corrected."""
    n = 0
    for r in rows:
        lpm, ts = r.get("lpm"), r.get("ts")
        if lpm is None or ts is None:
            continue
        r["q_ok"] = not fz.uncertain(ts)               # the heat of a time with an unknown zero: not trusted in fits
        off = fz.offset(ts)
        if off <= 0 or lpm <= off + 3.0:
            continue
        k = (lpm - off) / lpm
        r["lpm"] = lpm - off
        if r.get("q") is not None and not (r.get("q_net") and skip_net_since is not None and ts >= skip_net_since):
            r["q"] *= k
        n += 1
    return n


# ----------------------------------------------------------------------------------------------- the Water loop model
# The water side as its own model with its own short window (the last days of 5-minute data; the circuit changes:
# valves, a fancoil on or off, the pump steering): the water's heat capacity and the emitter law (model.water_step),
# the circuit as flow per pump rpm (a bypass or closing valves shift it), and the range it was fitted on.
CIRCUIT_SHIFT = 0.10     # a relative change of flow per rpm against the fit's median: the circuit has changed


def circuit_ratio(rows: list[dict]) -> dict | None:
    """Flow (l/min, corrected) per 1000 pump rpm over the rows with the pump running: median, spread, n."""
    v = sorted(r["lpm"] / r["prpm"] * 1000 for r in rows
               if r.get("lpm") is not None and r.get("prpm") and r["prpm"] > 500 and r["lpm"] > 3)
    if len(v) < 24:
        return None
    return {"lpm_per_krpm": round(v[len(v) // 2], 2), "p10": round(v[len(v) // 10], 2), "p90": round(v[9 * len(v) // 10], 2),
            "n": len(v)}


def house_envelope(rows: list[dict], days: int) -> dict:
    """The range the house fit saw (hourly rows of its window, the heat on): outdoor, heat, room, wind, sun."""
    def rng(k, on=False):
        v = sorted(r[k] for r in rows if r.get(k) is not None and (not on or (r.get("q") or 0) > 0.2))
        return [round(v[len(v) // 50], 1), round(v[-1 - len(v) // 50], 1)] if len(v) >= 24 else None
    return {"outdoor": rng("out"), "heat_kw": rng("q", True), "room": rng("room"), "wind": rng("wind"), "sun": rng("irr"),
            "window_days": days, "hours": len(rows)}


def envelope(rows: list[dict]) -> dict:
    """The range the Water loop fit saw (5-minute rows heating): flow, water (outlet/inlet), heat, room, days."""
    on = [r for r in rows if (r.get("q") or 0) >= 0.5]
    def rng(k):
        v = sorted(r[k] for r in on if r.get(k) is not None)
        return [round(v[len(v) // 50], 1), round(v[-1 - len(v) // 50], 1)] if len(v) >= 20 else None
    ts = [r["ts"] for r in rows if r.get("ts")]
    return {"lpm": rng("lpm"), "outlet": rng("flow"), "inlet": rng("inlet"), "heat_kw": rng("q"), "room": rng("room"),
            "days": round((max(ts) - min(ts)) / 86400, 1) if ts else 0.0}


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
# offset). A day's estimate that differs by more than JUMP_K from the one before marks a change (someone changed the
# menu, or a sensor): the history before it keeps its own offset.


CIRC_AFTER_MIN = 15.0    # min after the compressor stopped before the water counts as unheated
CIRC_MIN_ROWS = 6        # 5-minute periods of circulation for an estimate
APPROACH_MIN = 0.5       # K: the plate condenser's least approach at low output (outlet below the condensing temp)
APPROACH_TOL = 0.5       # K: the corrected outlet may exceed that bound by this (the desuperheating zone, sensors)
JUMP_K = 0.7             # K: a day's estimate this far from the day before: a change (menu or sensor)
LOW_HZ = 27.0            # running at or below this counts as low output for the physics bound
G_MPA = 0.101325


def _tsat(p_mpa: float) -> float:
    from .cycle_model import tsat
    return tsat(p_mpa)


class WaterCal:
    """Daily estimates [(day start ts, offset K, n)] and the offset in use at a time."""

    def __init__(self) -> None:
        self.days: list[tuple[float, float, int]] = []
        self.note = "no estimate yet (needs circulation with the compressor off and the exchanger sensor)"
        self.check: dict | None = None             # the physics bound of the last estimate

    # -------------------------------------------------------------------------------- estimation (5-minute rows)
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
            if any(r.get(k) is None for k in ("flow", "inlet", "hex")) or (r.get("lpm") or 0) < 5 or (r.get("dhw") or 0) > 0.05:
                continue
            per_day.setdefault(int(r["ts"] // 86400), []).append(0.5 * (r["flow"] + r["inlet"]) - r["hex"])
        est = [(d * 86400.0, _st.median(v), len(v)) for d, v in sorted(per_day.items()) if len(v) >= 2]
        if sum(n for _, _, n in est) < CIRC_MIN_ROWS:
            self.note = (f"too little circulation with the compressor off ({sum(n for _, _, n in est)} periods of 5 min, "
                         f"{CIRC_MIN_ROWS} needed)")
            return
        # the physics bound: at low output the corrected outlet must stay below the condensing temperature
        slack = []
        for r in rr:
            f, p = r.get("f"), r.get("hp_p")
            if f is None or not (15 <= f <= LOW_HZ) or p is None or r.get("flow") is None or (r.get("dhw") or 0) > 0.05:
                continue
            tc = _tsat(p / 1000.0 + G_MPA)
            off = self._at(est, r["ts"])
            slack.append((r["flow"] - off) - (tc - APPROACH_MIN))
        if slack:
            slack.sort()
            p90 = slack[int(0.9 * (len(slack) - 1))]
            self.check = {"periods": len(slack), "outlet_over_bound_p90_k": round(p90, 2), "ok": p90 <= APPROACH_TOL}
            if p90 > APPROACH_TOL:
                self.note = (f"estimate {est[-1][1]:+.2f} K not used: with it the outlet would still be {p90:.1f} K above "
                             f"what the condenser can give (check the high-pressure and exchanger sensors)")
                self.days = []
                return
        else:
            self.check = {"periods": 0, "ok": None}
        self.days = est
        jumps = [d for (d, o, _), (_, o0, _) in zip(est[1:], est) if abs(o - o0) > JUMP_K]
        self.note = (f"water readings {est[-1][1]:+.2f} K against the exchanger sensor ({sum(n for _, _, n in est)} periods "
                     f"of circulation over {len(est)} days)" + (f"; a change on {len(jumps)} day(s)" if jumps else ""))

    # -------------------------------------------------------------------------------- use
    @staticmethod
    def _at(est: list, ts: float) -> float:
        if not est:
            return 0.0
        days = [e[0] for e in est]
        i = bisect.bisect_right(days, ts) - 1
        if i < 0:
            return est[0][1]                      # before the first estimate: held back (unless a change was seen)
        # a change between days is a step; within a stretch without one the estimates are averaged
        j = i
        while j > 0 and abs(est[j][1] - est[j - 1][1]) <= JUMP_K:
            j -= 1
        k = i
        while k + 1 < len(est) and abs(est[k + 1][1] - est[k][1]) <= JUMP_K:
            k += 1
        return _st.median(e[1] for e in est[j:k + 1])

    def offset(self, ts: float) -> float:
        """K to subtract from an inlet or outlet reading at ts (0 without an estimate)."""
        return self._at(self.days, ts)

    def correct_rows(self, rows: list[dict], keys=("flow", "inlet", "flow_min")) -> int:
        """Subtract the offset from the water readings of history rows (in place). Returns rows changed."""
        if not self.days:
            return 0
        n = 0
        for r in rows:
            ts = r.get("ts")
            if ts is None:
                continue
            o = self.offset(ts)
            if o == 0.0:
                continue
            for k in keys:
                if r.get(k) is not None:
                    r[k] = r[k] - o
            n += 1
        return n

    def info(self, now: float) -> dict:
        return {"offset_k": round(self.offset(now), 2) if self.days else None, "note": self.note, "physics_check": self.check,
                "days": [(round(d), round(o, 2), n) for d, o, n in self.days[-14:]],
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
                f"(Back + Confirm + Right, 5 s → Sensor setup) lower both the inlet's and the outlet's offset by {step:.1f} K "
                f"(the same amount, so ΔT and the heat stay right); it changes the heat pump's own control, so afterwards "
                f"press Fit now and Apply")


def correct_history_rows(rows: list[dict], flow_zero: FlowZero, watercal: WaterCal | None, *,
                         net_since: float | None = None) -> dict:
    """THE correction of history rows (in place), used by every path (the fits, the unit calibration, the live
    comparison): the flow sensor's zero on the flow and the flow-based heat (rows marked q_net at or after net_since
    were recorded with the corrected flow already and keep their heat), then the water sensors' offset of each row's
    own day on the outlet, the inlet and the lowest outlet. watercal None: the water temperatures are left as read
    (*Correct the water temperatures* off). Returns {"flow": rows corrected, "water": rows corrected}."""
    n_flow = correct_rows(rows, flow_zero, net_since)
    n_water = watercal.correct_rows(rows) if watercal is not None else 0
    return {"flow": n_flow, "water": n_water}


# ========================================================================================== the recorder's statistics
# Read hourly long-term statistics from the recorder.


FIVE_MIN_DAYS = CFG["statistics"]["five_min_days"]   # 5-minute statistics fetched (the recorder keeps ~10 days)
HEATER_MIN_H = CFG["statistics"]["heater_min_h"]     # heater hours rose by more than this: the backup heater ran
POWER_SOURCES = {SRC_HEAT, SRC_ELEC, SRC_DHW}
ROW_KEYS = {SRC_ROOM: "room", SRC_OUTDOOR: "out", SRC_WIND: "wind", SRC_IRR: "irr",
            SRC_HEAT: "q", SRC_ELEC: "pel", SRC_DHW: "dhw", SRC_OUTLET: "flow", SRC_FREQ: "f", SRC_INLET: "inlet", SRC_HEATER_H: "hh",
            SRC_OUT_HP: "hp_out", SRC_HUMIDITY: "rh", SRC_BOILER_HEAT: "boiler", SRC_BOILER_ACTIVE: "bact",
            SRC_HP_PRESSURE: "hp_p", SRC_PUMP: "lpm", SRC_PUMP_SPEED: "prpm"}
FIT_KEYS = set(ROW_KEYS)                         # the house/heat pump fit's sources (fetch_rows)
ROW_KEYS.update({SRC_PIPE: "pipe", SRC_HEX_OUT: "hex", SRC_DISCHARGE: "dis", SRC_INSIDE_PIPE: "ipipe",
                 SRC_EVA_OUT: "eva", SRC_IPM: "ipm", SRC_FAN: "fan"})


def source_kind(hass, entity_id: str) -> tuple[str, float]:
    """('power', factor to kW) for W/kW sensors, ('energy', factor to kWh) for Wh/kWh meters (S0)."""
    st = hass.states.get(entity_id)
    return unit_kind(st.attributes.get("unit_of_measurement") if st else None)


async def _fetch(hass, sources: dict, keys, start, end, period: str) -> tuple[list[dict], list[str]]:
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period
    ids = {k: v for k, v in sources.items() if v and k in keys}
    legacy = ids.get(SRC_HEAT) == HOUSE_HEAT_POWER_ENTITY       # the house heat before its own sensor existed
    stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, end, set(ids.values()) | ({HEAT_POWER_ENTITY} if legacy else set()),
        period, None, {"mean", "min", "max", "change"})
    if legacy:
        stats = dict(stats)
        stats[HOUSE_HEAT_POWER_ENTITY] = house_heat_stats(stats.get(HOUSE_HEAT_POWER_ENTITY) or [],
                                                         stats.get(HEAT_POWER_ENTITY) or [])
    period_h = {"5minute": 1 / 12, "hour": 1.0, "day": 24.0}.get(period, 1.0)
    by_ts: dict[int, dict] = {}
    missing = []
    for key, eid in ids.items():
        rows = stats.get(eid) or []
        if not rows:
            missing.append(eid)
        kind, f = source_kind(hass, eid) if key in POWER_SOURCES else ("power", 1.0)
        name = ROW_KEYS[key]
        for r in rows:
            ts = r.get("start")
            ts = ts.timestamp() if isinstance(ts, datetime) else float(ts)
            d = by_ts.setdefault(int(ts), {})
            if kind == "energy":                        # S0 / energy meter: change per period → kW
                ch = r.get("change")
                if ch is not None and float(ch) >= 0:
                    d[name] = float(ch) * f / period_h
                continue
            m = r.get("mean")
            if key == SRC_BOILER_ACTIVE:                # any activity in the period counts: its maximum
                m = r.get("max") if r.get("max") is not None else m
            if m is not None:
                d[name] = float(m) * f
            if key == SRC_HEATER_H:                     # heater hours went up: the backup heater ran
                d["heater"] = (r.get("max") is not None and r.get("min") is not None
                               and float(r["max"]) - float(r["min"]) > HEATER_MIN_H)
            if key == SRC_OUTLET:                       # lowest outlet: a defrost pulls it below the inlet
                d["flow_min"] = None if r.get("min") is None else float(r["min"])
            if key == SRC_OUT_HP:                       # the reading moved: the alternative sensor switched, or a defrost
                d["hp_jump"] = (None if r.get("max") is None or r.get("min") is None
                                else float(r["max"]) - float(r["min"]))
            if key == SRC_HP_PRESSURE:                  # lowest pressure in the period: a defrost or a stop pulls it down
                d["hp_p_min"] = None if r.get("min") is None else float(r["min"])
            if key == SRC_PUMP_SPEED:                   # the pump stood still all period: the flow sensor's zero
                d["prpm_max"] = None if r.get("max") is None else float(r["max"])
            if key == SRC_FREQ:                         # hourly min/max tell whether it ran all period
                d["fmin"] = None if r.get("min") is None else float(r["min"])
                d["fmax"] = None if r.get("max") is None else float(r["max"])
    names = (list(dict.fromkeys(ROW_KEYS[k] for k in ids)) + (["fmin", "fmax"] if SRC_FREQ in ids else [])
             + (["flow_min"] if SRC_OUTLET in ids else []) + (["heater"] if SRC_HEATER_H in ids else [])
             + (["hp_jump"] if SRC_OUT_HP in ids else []) + (["prpm_max"] if SRC_PUMP_SPEED in ids else [])
             + (["hp_p_min"] if SRC_HP_PRESSURE in ids else []))
    return [{"ts": ts, **{k: by_ts[ts].get(k) for k in names}} for ts in sorted(by_ts)], missing


def _start_ts(r: dict) -> float:
    ts = r.get("start")
    return ts.timestamp() if isinstance(ts, datetime) else float(ts)


def house_heat_stats(house: list[dict], heat: list[dict]) -> list[dict]:
    """The House heat power's statistics, completed before its first one by the Heat power's: until 0.28 that sensor
    held the heat into the house (0 while heating the tank), the same meaning; from the House heat power's first
    statistic on (the update) only its own count."""
    first = min((_start_ts(r) for r in house), default=None)
    old = [r for r in heat if first is None or _start_ts(r) < first]
    return sorted(old + list(house), key=_start_ts)


async def fetch_rows(hass, sources: dict, days: int) -> tuple[list[dict], list[str]]:
    """Hourly rows for the fit, plus the list of sources that have no statistics."""
    from homeassistant.util import dt as dt_util
    end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    rows, missing = await _fetch(hass, sources, FIT_KEYS, end - timedelta(days=int(days)), end, "hour")
    for r in rows:
        for k in ROW_KEYS.values():
            r.setdefault(k, None)
    return rows, missing


def house_rows_own(rows: list[list], days: float, now: float, hybrid: bool) -> tuple[list[dict], set[int]]:
    """The Water loop model's and the off-drop fit's 5-minute rows from the integration's own history (ModelHistory
    rows, 180 days, the water already corrected) over the last `days`, in the recorder rows' keys: q the house heat,
    f the compressor, dhw the tank's heat (kW), flow_min below the inlet in a defrost, boiler / bact the second
    source. A row counts only with the corrected water (flow, inlet, lpm) and, with a hybrid source, its boiler
    fields. → (rows, the UTC days (ts // 86400) they cover: the recorder fills only the others)"""
    i = {k: n for n, k in enumerate(FIELDS)}
    cut, out, days_ok = now - days * 86400, [], set()
    for r in rows:
        r = list(r) + [None] * (len(FIELDS) - len(r))
        if r[0] < cut or None in (r[i["flow"]], r[i["inlet"]], r[i["lpm"]]) or (hybrid and r[i["boiler"]] is None):
            continue
        share, dfr = r[i["dhw"]] or 0.0, r[i["dfr"]] or 0.0
        ha = r[i["heat_all"]]
        out.append({"ts": r[0], "room": r[i["room"]], "out": r[i["out"]], "wind": r[i["wind"]], "irr": r[i["irr"]],
                    "q": r[i["heat"]], "f": r[i["hz"]], "flow": r[i["flow"]], "inlet": r[i["inlet"]], "lpm": r[i["lpm"]],
                    "dhw": share * max(0.0, ha) if ha is not None else (share * 10.0 if share else 0.0),
                    "flow_min": r[i["inlet"]] - 2.0 if dfr > 0 else r[i["flow"]],
                    "boiler": r[i["boiler"]], "bact": r[i["bact"]]})
        days_ok.add(int(r[0]) // 86400)
    return out, days_ok


def merge_house_rows(own: list[dict], own_days: set[int], rec: list[dict]) -> list[dict]:
    """The own rows, the recorder's 5-minute rows on the days the own history does not cover (sorted by ts)."""
    return sorted(own + [r for r in rec if int(r["ts"]) // 86400 not in own_days], key=lambda r: r["ts"])


async def fetch_rows_5min_house(hass, sources: dict, days: float, net_heat: str | None = None,
                                ratio: float = 1.0) -> list[dict]:
    """5-minute rows (short-term statistics, all there are in `days`) for the drop after the heat stops: room,
    outdoor, wind, sun, heat, the planned boiler heat. With net_heat (an entity) its heat is used where it was
    recorded, the source's heat × ratio before that (as the hourly fit does)."""
    from homeassistant.util import dt as dt_util
    end = dt_util.utcnow()
    end = end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)
    start = end - timedelta(days=days)
    rows, _ = await _fetch(hass, sources, {SRC_ROOM, SRC_OUTDOOR, SRC_WIND, SRC_IRR, SRC_HEAT, SRC_BOILER_HEAT,
                                           SRC_OUTLET, SRC_INLET, SRC_FREQ, SRC_DHW, SRC_BOILER_ACTIVE, SRC_PUMP,
                                           SRC_PUMP_SPEED},
                           start, end, "5minute")
    for r in rows:
        for k in ("room", "out", "wind", "irr", "q", "boiler", "flow", "inlet", "flow_min", "f", "dhw", "bact"):
            r.setdefault(k, None)
        if r["q"] is not None and net_heat:
            r["q"] *= ratio
    if net_heat:
        net, _ = await _fetch(hass, {**sources, SRC_HEAT: net_heat}, {SRC_HEAT}, start, end, "5minute")
        nq = {r["ts"]: r.get("q") for r in net}
        for r in rows:
            if nq.get(r["ts"]) is not None:
                r["q"] = nq[r["ts"]]
                r["q_net"] = True                       # the integration's own heat power (correct_rows)
    return rows


async def fetch_rows_5min_series(hass, sources: dict) -> list[dict]:
    """5-minute rows (short-term statistics, kept ~10 days) for the Unit heat factor's days before the own history kept
    the corrected water (unit_factors.py)."""
    from homeassistant.util import dt as dt_util
    if not sources.get(SRC_FREQ) or not sources.get(SRC_ELEC) or not sources.get(SRC_HEAT):
        return []
    end = dt_util.utcnow()
    end = end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)
    rows, _ = await _fetch(hass, sources, {SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_FREQ, SRC_PUMP, SRC_OUTLET, SRC_INLET,
                                           SRC_OUTDOOR, SRC_HUMIDITY},
                           end - timedelta(days=FIVE_MIN_DAYS), end, "5minute")
    return rows


async def fetch_rows_5min(hass, sources: dict) -> list[dict]:
    """5-minute rows (short-term statistics, kept ~10 days) for the start-up profile."""
    from homeassistant.util import dt as dt_util
    if not sources.get(SRC_FREQ):
        return []
    end = dt_util.utcnow()
    end = end.replace(minute=end.minute - end.minute % 5, second=0, microsecond=0)
    rows, _ = await _fetch(hass, sources, {SRC_HEAT, SRC_ELEC, SRC_DHW, SRC_FREQ, SRC_HP_PRESSURE, SRC_PUMP, SRC_PUMP_SPEED,
                                           SRC_OUTLET, SRC_INLET, SRC_HEX_OUT},
                           end - timedelta(days=FIVE_MIN_DAYS), end, "5minute")
    return rows


# ========================================================================================== the integration's own 5-minute history
# Compact 5-minute history for model research, kept apart from the recorder (which may keep only days).
#
# Each row: [ts, room °C, outdoor °C, wind km/h, irradiance W/m², heat into the house kW (5-min mean),
# electricity kW (5-min mean), DHW share 0..1, outdoor relative humidity %, compressor Hz (5-min mean, 0 when off),
# outdoor pipe °C (5-min mean), defrost share 0..1, defrost starts, the heat pump's outdoor reading °C (5-min mean),
# the alternative outdoor sensor's judged share on 0..1]. About 17 KB a day; the last KEEP_DAYS are kept.
# Fields added later (five in 0.25, the last two in 0.26) are None in older rows. They let defrosts, the frequency
# control and the air at the unit / the alternative sensor be studied over a whole winter (research only: the fits
# use the hourly statistics).


_S = CFG["statistics"]
KEEP_DAYS = _S["history_keep_days"]
FIELDS = ["ts", "room", "out", "wind", "irr", "heat", "elec", "dhw", "rh", "hz", "pipe", "dfr", "dfr_n", "hp_out", "alt",
          "flow", "inlet", "lpm", "heat_all", "boiler", "bact"]
OLD_LENS = (8, 13, 15, 18)     # rows before 0.25, of 0.25, before the corrected water (outlet, inlet, flow), before heat_all
# (heat_all: the Heat power, all water; boiler: the second source's planned heat kW, bact: its Boiler active share,
# both None without a hybrid source)
MAX_GAP_S = _S["history_max_gap_s"]   # a longer gap between samples is not integrated (HA was down)
COVER_S = _S["history_cover_s"]       # a 5-minute value needs at least this much sampled (half the slot)


class _Mean:
    """Time-weighted mean of a signal sampled at irregular moments (value held until the next sample)."""

    def __init__(self) -> None:
        self.last: tuple[float, float | None] | None = None
        self.sum = self.covered = 0.0

    def add(self, now: float, v: float | None) -> None:
        if self.last is not None and self.last[1] is not None:
            dt = now - self.last[0]
            if 0 < dt <= MAX_GAP_S:
                self.sum += self.last[1] * dt
                self.covered += dt
        self.last = (now, v)

    def take(self, now: float, min_cover: float) -> float | None:
        self.add(now, self.last[1] if self.last else None)
        v = self.sum / self.covered if self.covered >= min_cover else None
        self.sum = self.covered = 0.0
        return v


def _r(v, n):
    return None if v is None else round(float(v), n)


class ModelHistory:
    def __init__(self, rows: list | None = None) -> None:
        self.rows: list[list] = rows or []
        self._heat, self._elec, self._dhw = _Mean(), _Mean(), _Mean()
        self._hz, self._pipe, self._dfr = _Mean(), _Mean(), _Mean()
        self._hp_out, self._alt = _Mean(), _Mean()
        self._flow, self._inlet, self._lpm = _Mean(), _Mean(), _Mean()
        self._heat_all, self._boiler, self._bact = _Mean(), _Mean(), _Mean()
        self._dfr_n, self._was_dfr = 0, False

    def sample(self, now: float, heat: float | None, elec: float | None, dhw: bool, heat_all: float | None = None) -> None:
        """Called with every live update (heat: into the house, 0 during hot water; heat_all: the Heat power, all heat
        into the water incl. the tank)."""
        self._heat.add(now, heat)
        self._heat_all.add(now, heat_all)
        self._elec.add(now, elec)
        self._dhw.add(now, 1.0 if dhw else 0.0)

    def sample_boiler(self, now: float, heat_kw: float | None, active: float | None) -> None:
        """The hybrid's second source with every live update: its planned heat now (kW, 0 when off; None: no hybrid)
        and the source Boiler active (None: not set)."""
        self._boiler.add(now, heat_kw)
        self._bact.add(now, active)

    def sample_water(self, now: float, flow: float | None, inlet: float | None, lpm: float | None) -> None:
        """The corrected water with every live update: outlet and inlet °C (less the sensors' offset), pump flow l/min
        (less the flow sensor's zero)."""
        self._flow.add(now, flow)
        self._inlet.add(now, inlet)
        self._lpm.add(now, lpm)

    def sample_hp(self, now: float, hz: float | None, pipe: float | None, defrost: bool,
                  reading: float | None = None, alt_on: bool | None = None) -> None:
        """Heat-pump state with every live update: compressor Hz (0 when off), outdoor pipe, defrost, its outdoor
        reading and the alternative sensor's judged state (None: no such sensor)."""
        self._hp_out.add(now, reading)
        self._alt.add(now, None if alt_on is None else (1.0 if alt_on else 0.0))
        self._hz.add(now, hz)
        self._pipe.add(now, pipe)
        self._dfr.add(now, 1.0 if defrost else 0.0)
        if defrost and not self._was_dfr:
            self._dfr_n += 1
        self._was_dfr = defrost

    def close(self, now: float, room: float | None, out: float | None, wind: float | None,
              irr: float | None, rh: float | None = None) -> list | None:
        """End of a 5-minute slot: append a row (None where unknown) and drop rows older than KEEP_DAYS."""
        cover = COVER_S                                # at least half the slot sampled
        row = [int(now), _r(room, 3), _r(out, 2), _r(wind, 1), _r(irr, 0), _r(self._heat.take(now, cover), 3),
               _r(self._elec.take(now, cover), 3), _r(self._dhw.take(now, cover), 2),
               _r(rh, 0), _r(self._hz.take(now, cover), 1), _r(self._pipe.take(now, cover), 2),
               _r(self._dfr.take(now, cover), 2), self._dfr_n, _r(self._hp_out.take(now, cover), 2),
               _r(self._alt.take(now, cover), 2), _r(self._flow.take(now, cover), 2),
               _r(self._inlet.take(now, cover), 2), _r(self._lpm.take(now, cover), 2),
               _r(self._heat_all.take(now, cover), 3), _r(self._boiler.take(now, cover), 3),
               _r(self._bact.take(now, cover), 2)]
        self._dfr_n = 0
        if room is None and row[5] is None:
            return None
        self.rows.append(row)
        cut = now - KEEP_DAYS * 86400
        if self.rows and self.rows[0][0] < cut:
            self.rows = [r for r in self.rows if r[0] >= cut]
        return row

    def days(self) -> float:
        return round((self.rows[-1][0] - self.rows[0][0]) / 86400, 1) if len(self.rows) > 1 else 0.0

    def to_dict(self) -> dict:
        return {"fields": FIELDS, "rows": self.rows}

    @classmethod
    def from_dict(cls, data: dict | None) -> "ModelHistory":
        rows = (data or {}).get("rows") or []
        out = []
        for r in rows:
            if isinstance(r, list) and (len(r) in OLD_LENS or len(r) == len(FIELDS)):
                out.append(list(r) + [None] * (len(FIELDS) - len(r)))     # older rows: the new fields unknown
        return cls(out)


# ============================================================================================ the heat counters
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
        return [round(self.delivered, 4), round(self.cooling, 4), round(self.defrost, 4), round(self.house, 4),
                round(self.hot_water, 4)]

    @classmethod
    def from_list(cls, v) -> "HeatCounters":
        try:
            vals = [float(x) for x in v]
            if len(vals) not in (3, 5):                # 3: before the house / hot water split (they start at 0)
                raise ValueError(vals)
            return cls(*(max(0.0, x) for x in vals))
        except (TypeError, ValueError):
            return cls()
