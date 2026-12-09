"""The water temperature sensors' absolute offset (like hydraulics.FlowZero for the flow sensor).

The heat pump's service menu lets an installer shift each water sensor by −2…+2 °C ("Sensor setup"); a shift, or a
sensor's own error, moves inlet and outlet together without changing their difference (the heat stays right) but puts
every water temperature off: the house's emitter law, the water node, the COP tables and the refrigerant model then
work on a water 1-2 K off (the developer's unit: inlet +1.5, outlet +2.0 in the menu; the readings ~2 K high, the
emitter exponent fitted 1.4 instead of ~1.1, the plate condenser apparently heating the water above the condensing
temperature).

Two independent estimates of the offset (reading − true, K; positive: the readings are high):
1. circulation: compressor off, pump running, at least CIRC_AFTER_MIN after a stop, settled: the water passes the
   unit unheated, so the exchanger sensor (TOP49 Main_Hex_Outlet_Temp, no menu offset) reads the same water as inlet
   and outlet: offset = water reading − exchanger;
2. physics: running steadily at low output the plate condenser leaves the water at least APPROACH_MIN below the
   condensing temperature (from the high pressure, TOP64, checked against the outdoor sensors at standstill): the
   outlet reading above that bound is offset.
The offset is used when circulation gives one (≥ CIRC_MIN_ROWS periods) and the physics bound does not contradict it
(the corrected outlet at most APPROACH_TOL above its bound). The models then take every inlet/outlet reading minus
the offset; the steering keeps the heat pump's own readings (the water target sent is the planned true one plus the
offset). A day's estimate that differs by more than JUMP_K from the one before marks a change (someone changed the
menu, or a sensor): the history before it keeps its own offset."""
from __future__ import annotations

import bisect
import statistics as _st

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
