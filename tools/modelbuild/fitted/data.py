"""What the fitted model (ADR-0013) is fitted on, from the files HeishaOpt collects anyway: the hardware files
(hw/hardware: Model and Series), their certified and tested points (hw/data) and the known frequency limits."""
from __future__ import annotations

import functools
import os

import numpy as np

from .. import aux_loads as AUX, core, limits as LIM

PH = core.load_module("models.physics")
CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config", "fitted.yaml")


@functools.lru_cache(maxsize=None)
def config() -> dict:
    return core.load_module("config").load(CONFIG)


@functools.lru_cache(maxsize=None)
def models() -> dict:
    """{code: the Model with its Series' values filled in}."""
    return {code: AUX.resolved(code) for code in core.load_module("hardware_config").load_models()}


def rated_heat(code: str) -> float:
    """kW at A7/W35 of the Model's certificate, else of its test, else the size in its name."""
    doc = models()[code]
    for kind in config()["points"]["kinds"]:
        for s in doc["table_points"]["sources"]:
            if s["kind"] == kind and s.get("rated_w35_heat_kw") is not None:
                return float(s["rated_w35_heat_kw"])
    return float(core.load_module("hardware_config").value(doc["capacity_kw"]))


def humidity(outdoor_c: float) -> float:
    """% relative humidity of the outdoor air of a test (EN 14511-2: a wet bulb temperature at the usual points)."""
    c = config()["points"]
    wet = dict(c["wet_bulb_c"]).get(outdoor_c)
    if wet is None:
        return c["humidity_cold_pct" if outdoor_c < c["cold_below_c"] else "humidity_pct"]
    return 100 * (PH.psat(wet) - PH.PSYCHRO_A * PH.P_ATM * (outdoor_c - wet)) / PH.psat(outdoor_c)


@functools.lru_cache(maxsize=None)
def units() -> dict:
    """{code: what the model needs to know of it} (fitted_unit.py: the keys)."""
    HC, out = core.load_module("hardware_config"), {}
    for code, doc in models().items():
        c, pump = HC.constants(doc), doc.get("pump") or {}
        guessed = doc["series"] in config()["estimated_displacement"]
        flow = HC.value(pump.get("rated_flow_lpm")) or rated_heat(code) / (
            PH.CW * config()["points"]["return_below_w35_k"])
        out[code] = {
            "ref": HC.value(doc["refrigerant"]),
            "disp": None if guessed else round(c["compressor_displacement_m3"] * 1e6, 2),
            "rf": round(float(flow), 1),
            "dp": float(HC.value(pump.get("internal_pressure_drop_kpa")) or config()["points"]["pressure_drop_kpa"]),
            "air": round(c["coil_airflow_520rpm_m3_per_s"] * 60 * HC.value(doc["fan_rated_rpm"]) / 520, 1),
            "sc": float(c.get("subcooler_present") or 0), "vi": float(c.get("injection_present") or 0)}
    return out


def limits(code: str, outdoor_c: float) -> tuple[float, float]:
    """The lowest and highest Hz known with confidence at this outdoor temperature (0, inf: not known)."""
    known, sure = LIM.inputs(code), config()["limits"]["confidence"]

    def of(row, key):
        good = row and row.get(key) is not None and (row.get(f"{key}_confidence") or row.get("confidence")) in sure
        return float(row[key]) if good else None
    rows = [r for r in known["frequency_limits"] if r["outdoor_c"] <= outdoor_c] or known["frequency_limits"][:1]
    row = rows[-1] if rows else None
    step = LIM.step_at(known["frequency_max_steps"], outdoor_c) or row
    return of(row, "min_hz") or 0.0, of(step, "max_hz") or np.inf


def points(kinds=None) -> dict:
    """The points of these kinds (default: the fitted ones), a value per point in arrays: code, kind, outdoor_c,
    water_c, humidity_pct, return_c, flow_lpm, heat_kw, elec_kw (as published), low_hz, high_hz, weight. A test that is
    listed for several Models counts once: its weight is shared."""
    c, rows = config()["points"], []
    for code, doc in models().items():
        kind = {s["id"]: s["kind"] for s in doc["table_points"]["sources"]}
        left_out = {(x.get("climate"), x.get("application")) for x in doc.get("keymark_exclusions") or []}
        for p in doc["table_points"]["points"]:
            air, water, heat = float(p["outdoor_c"]), float(p["water_c"]), float(p["heat_kw"])
            if (kind[p["src"]] not in (kinds or c["kinds"]) or air > c["warmest_outdoor_c"]
                    or (p.get("climate"), p.get("application")) in left_out):
                continue
            medium = p["application"] == "W55" if p.get("application") else water > 35 and kind[p["src"]] == "tested"
            flow = rated_heat(code) / (PH.CW * c["return_below_w55_k" if medium else "return_below_w35_k"])
            rows.append((code, kind[p["src"]], air, water, humidity(air), water - heat / (PH.CW * flow), flow,
                         heat, float(p["elec_kw"]), *limits(code, air)))
    names = ("code", "kind", "outdoor_c", "water_c", "humidity_pct", "return_c", "flow_lpm", "heat_kw", "elec_kw",
             "low_hz", "high_hz")
    out = {k: np.array(v) for k, v in zip(names, zip(*rows))}
    tests = [r[2:4] + (r[7], round(r[8], 4)) for r in rows]
    count = {t: tests.count(t) for t in set(tests)}
    return out | {"weight": np.array([1 / count[t] for t in tests])}
