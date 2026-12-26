"""An optional heat meter (a MID meter on the heating water; setup: *I have a heat meter*): its water flow, outlet
(flow) and inlet (return) temperature, and its heat power if it gives one, replace HeishaMon's corrected readings as
the measured truth (no flow-zero or water-offset correction on them). Without the box ticked nothing changes.

The heat pump still controls on its own raw sensors, so everything written to it (the water target, the heating
curve) stays on HeishaMon's raw scale: coordinator.water_off() is then the offset of HeishaMon's outlet against the
meter's, learned from the two in parallel (MeterOffset); every corrected → raw conversion goes through it.

History: the fit rows take the meter's statistics where it has them (correct_meter_rows), HeishaMon's corrected values
(measured_history.correct_history_rows) before that, as for the corrected sensors since flow_corr_since."""
from __future__ import annotations

import statistics as _st

from ..config import CFG
from ..models.physics import cw
from ..models.rounding import rnd

OPT_HEAT_METER = "heat_meter"                 # options: the box *I have a heat meter*
SRC_M_FLOW = "meter_flow"                     # the meter's water flow (l/min, l/h, m³/h: converted to l/min)
SRC_M_OUT = "meter_outlet"                    # its outlet (flow) temperature (°C)
SRC_M_IN = "meter_inlet"                      # its inlet (return) temperature (°C)
SRC_M_HEAT = "meter_heat"                     # optional: its own heat power (W, kW)
METER_SOURCES = [SRC_M_FLOW, SRC_M_OUT, SRC_M_IN, SRC_M_HEAT]
METER_REQUIRED = [SRC_M_FLOW, SRC_M_OUT, SRC_M_IN]
ROW_KEYS = {SRC_M_FLOW: "m_lpm", SRC_M_OUT: "m_flow", SRC_M_IN: "m_inlet", SRC_M_HEAT: "m_q"}   # history row names

_C = CFG["heat_meter"]
SAMPLE_S = _C["sample_s"]
WINDOW_S = _C["window_h"] * 3600
MIN_SAMPLES = _C["min_samples"]
STEADY_K = _C["steady_k"]
FIT_N_SHARE = _C["fit_n_share"]

# l/min per unit of the flow sensor (its unit_of_measurement); unknown: None (the flow is not used)
FLOW_UNITS = {"l/min": 1.0, "L/min": 1.0, "l/h": 1 / 60, "L/h": 1 / 60, "m³/h": 1000 / 60, "m3/h": 1000 / 60,
              "l/s": 60.0, "L/s": 60.0, "m³/s": 60000.0, "m3/s": 60000.0, "m³/min": 1000.0, "m3/min": 1000.0}


def flow_factor(unit: str | None) -> float | None:
    """l/min per unit of a flow sensor; None for a unit that is not a flow (or missing)."""
    return FLOW_UNITS.get((unit or "").strip())


def to_lpm(value: float | None, unit: str | None) -> float | None:
    f = flow_factor(unit)
    return None if value is None or f is None else value * f


def active(options: dict | None) -> bool:
    """The box is ticked and the meter's flow, outlet and inlet are set."""
    o = options or {}
    return bool(o.get(OPT_HEAT_METER)) and all(o.get(k) for k in METER_REQUIRED)


def sensors(options: dict | None) -> list:
    """The meter's entities, as stored with the time they were added."""
    return [(options or {}).get(k) for k in METER_SOURCES]


def since(stored, options: dict | None, now: float) -> float:
    """From when HeishaOpt's own house heat is this meter's: the stored time while the sensors are the same, else now
    (the meter just added, other sensors, or added before this was kept: the meter's own history then serves for all of
    it)."""
    try:
        ts, ids = stored
        if list(ids) == sensors(options):
            return float(ts)
    except (TypeError, ValueError):
        pass
    return now


def heat_kw(lpm: float | None, t_out: float | None, t_in: float | None) -> float | None:
    """Heat (kW) from flow (l/min) × cp × ΔT of the heating liquid (physics.cw), signed (negative in a defrost)."""
    if lpm is None or t_out is None or t_in is None:
        return None
    return cw() * lpm * (t_out - t_in)


class MeterOffset:
    """HeishaMon's raw outlet − the meter's outlet (K), learned from the two in parallel: the median of the samples of
    the last WINDOW_S, taken at most every SAMPLE_S while water circulates, outside a defrost and with the meter's
    outlet steady (the two sensors update at different moments). None until MIN_SAMPLES."""

    def __init__(self) -> None:
        self.samples: list[tuple[float, float]] = []
        self._last_meter: float | None = None

    def sample(self, now: float, raw_out: float | None, meter_out: float | None, lpm: float | None,
               unsafe: bool = False) -> None:
        prev, self._last_meter = self._last_meter, meter_out
        if (raw_out is None or meter_out is None or unsafe or lpm is None
                or lpm < CFG["house"]["water_pump_min_lpm"] or prev is None or abs(meter_out - prev) > STEADY_K):
            return
        if self.samples and now - self.samples[-1][0] < SAMPLE_S:
            return
        self.samples.append((now, raw_out - meter_out))
        cut = now - WINDOW_S
        while self.samples and self.samples[0][0] < cut:
            self.samples.pop(0)

    @property
    def offset(self) -> float | None:
        return _st.median(d for _, d in self.samples) if len(self.samples) >= MIN_SAMPLES else None

    def to_list(self) -> list:
        return [list(x) for x in self.samples]

    def load(self, data) -> None:
        try:
            self.samples = [(float(t), float(d)) for t, d in (data or [])]
        except (TypeError, ValueError):
            self.samples = []

    def info(self) -> dict:
        o = self.offset
        return {"offset_k": rnd(o, "temperature"), "samples": len(self.samples), "needed": MIN_SAMPLES}


def correct_meter_rows(rows: list[dict], house_since: float | None = None) -> int:
    """History rows with the meter's statistics (m_lpm, m_flow, m_inlet; m_q optional): the meter's values replace the
    flow, the outlet, the inlet and the flow-based heat (its own heat where it has it), with no zero or offset
    correction; the lowest outlet (HeishaMon's) moves by that row's own raw − meter difference. Rows marked q_house
    at or after house_since (the integration's own house heat, already from the meter: coordinator.meter_house_since)
    keep their heat. Marks the rows
    `meter`; returns how many. Rows without meter statistics are left for measured_history.correct_history_rows."""
    n = 0
    for r in rows:
        lpm, out, inl = r.get("m_lpm"), r.get("m_flow"), r.get("m_inlet")
        if lpm is None or out is None or inl is None:
            continue
        raw = r.get("flow")
        if r.get("flow_min") is not None and raw is not None:
            r["flow_min"] = r["flow_min"] - (raw - out)
        r["flow"], r["inlet"], r["lpm"] = out, inl, lpm
        if "q" in r and not (r.get("q_house") and house_since is not None and r.get("ts") is not None
                             and r["ts"] >= house_since):
            r["q"] = r["m_q"] if r.get("m_q") is not None else heat_kw(lpm, out, inl)
        r["q_ok"] = True
        r["meter"] = True
        n += 1
    return n
