"""The water side between the heat pump and the house: the pump and the circuit's resistance. Separate from the
refrigerant model (the machine, refrigerant.py) because it changes with the house: thermostatic valves, pump settings,
the fancoils in cooling, our own pump steering.

Pressure drop Δp = Δp_internal(Q) + k_ext·Q²: the heat pump's own part from the service manual (12 kPa at 14.3 l/min
on the 5 kW J, 22 at 20.1 on the 7, 32 at 25.8 on the 9: Δp ≈ 12·(Q/14.3)^1.85 kPa), the circuit's part learned.
The pump's electricity on the developer's unit, measured with the compressor off: 5.3 W + 1.98 W·(rpm/1000)³ at
l/min = −3.15 + 10.31·rpm/1000 (the radiator circuit; 28 W at ~2000 rpm)."""
from __future__ import annotations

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
            import bisect
            i = bisect.bisect_right([e[0] for e in ev], ts)
            (t0, z0), (t1, z1) = ev[i - 1], ev[i]
            z = z0 + (z1 - z0) * (ts - t0) / max(1e-9, t1 - t0)
        return max(0.0, z - ZERO_OK)

    def uncertain(self, ts: float, gap_s: float = 7 * 86400.0, lpm: float = 0.3) -> bool:
        """The zero at ts is not known well: no measurement within gap_s, and an offset around it (a neighbour above
        lpm, or the two neighbours differ by more): then the flow-based heat of that time should not be trusted."""
        if not self.events:
            return False
        import bisect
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


# ------------------------------------------------------------------------------------------ the hydraulic part (shadow)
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
    """The range the hydraulic fit saw (5-minute rows heating): flow, water (outlet/inlet), heat, room, days."""
    on = [r for r in rows if (r.get("q") or 0) >= 0.5]
    def rng(k):
        v = sorted(r[k] for r in on if r.get(k) is not None)
        return [round(v[len(v) // 50], 1), round(v[-1 - len(v) // 50], 1)] if len(v) >= 20 else None
    ts = [r["ts"] for r in rows if r.get("ts")]
    return {"lpm": rng("lpm"), "outlet": rng("flow"), "inlet": rng("inlet"), "heat_kw": rng("q"), "room": rng("room"),
            "days": round((max(ts) - min(ts)) / 86400, 1) if ts else 0.0}
