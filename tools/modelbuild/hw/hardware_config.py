"""The hardware files (ADR-0001, ADR-0002, ADR-0004): the model build's inputs (tools/modelbuild: the unit maps, the
manifest, docs/supported-models.md).

hardware/series/<id>.yaml    one Series: refrigerant, compressor, the outdoor-temperature grid of the frequency limits,
                             the constants its Models share and the service manual's deice condition (each value with
                             its source)
hardware/models/<code>.yaml  one Model: what differs from its Series (a Model overrides its Series one level deep),
                             capacity, charge, backup heater and its Verified limits only (ADR-0011): frequency limits
                             on the Series grid and frequency_max_steps, every row with `verified: <date>`; limits not
                             verified yet are Proposals in the Series' Frequency log (frequency_log.py), the limits a
                             Unit uses come from limits.py
hardware/refrigerants/       one file per refrigerant (refrigerant.py reads them)

A value is a mapping {value: ..., source: "..."}; an unknown value is {value: null, note: "..."}. validate() checks
the schema, the Series grid, the maximum frequency (never lower when colder), a verified date on every limit row
(check_verified), the Unit heaters (unit_heaters, ADR-0010) and a source per value. Pure Python, no
Home Assistant."""
from __future__ import annotations

import os
import re

from . import refrigerant as RF
from .config import ConfigError, load as _load

# the names a Series or Model file may use under constants and own_fit (the parameters of the first cycle model (v9), retired,
# kept as the hardware files' vocabulary)
CONSTANT_NAMES = frozenset({
    "antifreeze_heater_kw",
    "coil_airflow_520rpm_m3_per_s",
    "coil_airflow_exponent",
    "coil_conductance_kw_per_k",
    "coil_latent_share",
    "coil_ua_kw_per_k",
    "compartment_rise_k",
    "compressor_displacement_m3",
    "compressor_rps_per_hz",
    "compressor_efficiency",
    "compressor_leakage_share",
    "compressor_leakage_speed_exponent",
    "compressor_shell_loss_kw_per_k",
    "delta_t_sensor_offset_k",
    "discharge_pressure_drop_coefficient",
    "discharge_sensor_offset_k",
    "discharge_time_constant_min",
    "economiser_effectiveness",
    "efficiency_ratio_curvature",
    "efficiency_ratio_slope",
    "efficiency_speed_curvature",
    "exhaust_recirculation_share",
    "fan_dead_share",
    "fan_power_700rpm_kw",
    "friction_constant_kw",
    "friction_viscous_kw",
    "frost_heaters_kw",
    "frost_latent_loss_share",
    "hex_outlet_sensor_condensing_pull",
    "hex_outlet_sensor_offset_k",
    "high_pressure_sensor_offset_mpa",
    "ice_conductance_loss",
    "injection_on_above_ratio",
    "injection_on_below_air_c",
    "injection_present",
    "injection_pressure_factor",
    "inside_pipe_sensor_offset_k",
    "inverter_loss_quadratic_per_kw",
    "inverter_loss_share",
    "ipm_rise_k",
    "ipm_rise_k_per_w",
    "liquid_subcooling_share",
    "microclimate_running_share",
    "outside_pipe_sensor_offset_k",
    "pin_volumetric_to_rated",
    "plate_hex_area_m2",
    "plate_hex_gas_zone_share",
    "plate_hex_liquid_zone_share",
    "plate_hex_refrigerant_flow_exponent",
    "plate_hex_refrigerant_ua_kw_per_k",
    "plate_hex_ua_per_area_kw_per_k_m2",
    "plate_hex_water_flow_exponent",
    "plate_hex_water_ua_kw_per_k",
    "rated_volumetric_efficiency",
    "refrigerant_cooled_loss_kw",
    "reversing_valve_exchange_kw_per_k",
    "running_base_power_kw",
    "scroll_builtin_ratio",
    "scroll_compressor",
    "speed_offset_hz",
    "speed_scale",
    "startup_heat_deficit_kw",
    "startup_time_constant_min",
    "subcooler_bypass_cold_rise",
    "subcooler_bypass_share",
    "subcooler_effectiveness",
    "subcooler_present",
    "subcooling_rise_low_speed_share",
    "suction_pressure_drop_k",
    "suction_superheat_k",
    "superheat_rise_low_speed_k",
    "volumetric_efficiency_factor",
    "volumetric_loss",
    "water_sensor_compartment_coupling",
    "water_sensors_offset_k",
    "water_side_loss_kw_per_k",
})

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hardware")
GRID_KEYS = ("outdoor_c", "min_hz", "max_hz")


def _yaml(path: str) -> dict:
    try:
        doc = _load(path)
    except (ConfigError, ValueError) as err:
        raise ConfigError(f"{os.path.relpath(path, DIR)}: {err}") from err
    if not isinstance(doc, dict):
        raise ConfigError(f"{os.path.relpath(path, DIR)}: not a mapping")
    return doc


def _dir(sub: str, directory: str) -> dict[str, dict]:
    d = os.path.join(directory, sub)
    return {n[:-5]: _yaml(os.path.join(d, n)) for n in sorted(os.listdir(d)) if n.endswith(".yaml")}


def load_series(directory: str = DIR) -> dict[str, dict]:
    return _dir("series", directory)


def load_model_files(directory: str = DIR) -> dict[str, dict]:
    """The Model files as written (hardware values and frequency limits only, ADR-0011)."""
    return _dir("models", directory)


def load_model(code: str, directory: str = DIR) -> dict | None:
    """One Model file with its public data attached (as load_models); None without a file."""
    path = os.path.join(directory, "models", f"{code}.yaml")
    if not os.path.exists(path):
        return None
    m = _yaml(path)
    attach_public_data(code, m, os.path.join(os.path.dirname(os.path.abspath(directory)), "data"))
    return m


def load_models(directory: str = DIR) -> dict[str, dict]:
    """The Model files with their public data attached (ADR-0011; never stored in the Model files): `table_points`
    ({sources, points}: the Panasonic points of hw/data/panasonic/ and the KEYMARK declared points computed from the
    raw CSVs in hw/data/keymark/) and the KEYMARK `keymark_exclusions` / `keymark_corrections` of subtypes.yaml."""
    models = _dir("models", directory)
    data = os.path.join(os.path.dirname(os.path.abspath(directory)), "data")
    for code, m in models.items():
        attach_public_data(code, m, data)
    return models


def _panasonic_sources(data: str) -> dict[str, list[dict]]:
    path = os.path.join(data, "panasonic", "sources.yaml")
    out: dict[str, list[dict]] = {}
    if os.path.exists(path):
        for s in (_load(path) or {}).get("sources") or []:
            out.setdefault(s["model"], []).append({"id": s["id"], "kind": "panasonic",
                                                   **{k: v for k, v in s.items() if k not in ("model", "id")}})
    return out


def _num(x: str):
    v = float(x)
    return int(v) if v == int(v) and "." not in x and "e" not in x.lower() else v


def _panasonic_points(data: str, code: str) -> list[dict]:
    import csv
    path = os.path.join(data, "panasonic", f"{code}.csv")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return [{"src": r["src"], "outdoor_c": _num(r["outdoor_c"]), "water_c": _num(r["water_c"]),
                 "heat_kw": float(r["heat_kw"]), "elec_kw": float(r["elec_kw"])}
                for r in csv.DictReader(f) if r.get("mode", "heating") == "heating"]


def _tested(data: str, code: str) -> tuple[list[dict], list[dict]]:
    """(sources, points) of a Model's tested EN 14511 points (hw/data/tested/, ADR-0010 amendment of 17 Dec 2026):
    the declarations of a Model no HP KEYMARK certificate lists, each backed by a test report. The source entry also
    carries the rated A7/W35 and A7/W55 points (rated_w35_heat_kw, ...), as a KEYMARK source does."""
    import csv
    path = os.path.join(data, "tested", "sources.yaml")
    if not os.path.exists(path):
        return [], []
    srcs = [{"id": s["id"], "kind": "tested", **{k: v for k, v in s.items() if k not in ("model", "id")}}
            for s in (_load(path) or {}).get("sources") or [] if s.get("model") == code]
    cpath = os.path.join(data, "tested", f"{code}.csv")
    if not srcs or not os.path.exists(cpath):
        return [], []
    with open(cpath, encoding="utf-8", newline="") as f:
        pts = [{"src": r["src"], "outdoor_c": _num(r["outdoor_c"]), "water_c": _num(r["water_c"]),
                "heat_kw": float(r["heat_kw"]), "elec_kw": float(r["elec_kw"]), "cop": float(r["cop"]),
                "part_load": r.get("part_load", "0") == "1"}
               for r in csv.DictReader(f) if r.get("mode", "heating") == "heating"]
    for s in srcs:
        for p in pts:
            if p["src"] == s["id"] and p["outdoor_c"] == 7 and p["water_c"] in (35, 55) and not p["part_load"]:
                s[f"rated_w{p['water_c']}_heat_kw"], s[f"rated_w{p['water_c']}_elec_kw"] = p["heat_kw"], p["elec_kw"]
    return srcs, pts


_PAN: dict = {}


def attach_public_data(code: str, m: dict, data: str) -> None:
    """Attach a Model's table points, KEYMARK exclusions and corrections from the data files (in place)."""
    from . import keymark_data as KD
    key = (data, os.path.getmtime(os.path.join(data, "panasonic", "sources.yaml"))
           if os.path.exists(os.path.join(data, "panasonic", "sources.yaml")) else 0)
    if key not in _PAN:
        _PAN.clear()
        _PAN[key] = _panasonic_sources(data)
    srcs = [dict(s) for s in _PAN[key].get(code, [])]
    pts = _panasonic_points(data, code) if srcs else []
    m["table_points"] = {"sources": srcs, "points": pts}
    tsrcs, tpts = _tested(data, code)
    m["table_points"]["sources"].extend(tsrcs)
    m["table_points"]["points"].extend(tpts)
    kdir = os.path.join(data, "keymark")
    if os.path.exists(os.path.join(kdir, "subtypes.yaml")):
        r = KD.points_for(code, panasonic_tables(m), kdir)
        if r:
            m["table_points"]["sources"].append(r[0])
            m["table_points"]["points"].extend(r[1])
        exc, corr = KD.model_rules(code, kdir)
        if exc:
            m["keymark_exclusions"] = exc
        if corr:
            m["keymark_corrections"] = corr
    if not m["table_points"]["sources"]:
        del m["table_points"]


def value(entry):
    """The value of a {value, source} entry (None when unknown); a plain value passes through."""
    return entry.get("value") if isinstance(entry, dict) and "value" in entry else entry


def resolve(model: dict, series: dict) -> dict:
    """The Model with its Series under it: the Model's keys override, mappings one level deep (constants, plate_hex)."""
    out = {k: v for k, v in series.items() if k not in ("series", "models", "name")}
    for k, v in model.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and "value" not in v:
            out[k] = {**out[k], **v}
        else:
            out[k] = v
    out["series"] = model.get("series")
    out["series_name"] = series.get("name")
    return out


def plate_area_m2(plate_hex: dict | None) -> float | None:
    """The plate exchanger's heat-transfer area: (plates − 2) × width × length."""
    if not isinstance(plate_hex, dict):
        return None
    n, w, ln = (value(plate_hex.get(k)) for k in ("plates", "plate_width_mm", "plate_length_mm"))
    if None in (n, w, ln):
        return None
    return (n - 2) * w * ln / 1e6


def constants(doc: dict, with_refrigerant: bool = True) -> dict:
    """The hardware constants of one Series or Model file (its own values only, not inherited)."""
    out = {k: value(v) for k, v in (doc.get("constants") or {}).items() if value(v) is not None}
    if with_refrigerant and value(doc.get("refrigerant")):
        out["_fluid"] = value(doc["refrigerant"])
    area = plate_area_m2(doc.get("plate_hex"))
    if area is not None:
        out["plate_hex_area_m2"] = area
    return out


# ---------------------------------------------------------------------------------------------------------- checks
def _sourced(entry, where: str, errors: list[str]) -> None:
    if not isinstance(entry, dict) or "value" not in entry:
        errors.append(f"{where}: expected {{value, source}} (or {{value: null, note}})")
        return
    if entry["value"] is None:
        if not entry.get("note"):
            errors.append(f"{where}: an unknown value needs a note")
    elif not entry.get("source"):
        errors.append(f"{where}: a value needs a source")


def _check_block(doc: dict, keys: tuple, where: str, errors: list[str]) -> None:
    for k in keys:
        if k in doc:
            if isinstance(doc[k], dict) and "value" not in doc[k]:
                for kk, vv in doc[k].items():
                    _sourced(vv, f"{where}.{k}.{kk}", errors)
            else:
                _sourced(doc[k], f"{where}.{k}", errors)


DEICE_KEYS = ("pipe_line_c", "min_heating_min", "pipe_below_min", "auto_force_after_h", "auto_force_below_outdoor_c")
# used where a Series leaves a deice value unknown: the trigger all Series' manuals share
DEICE_FALLBACK = {"min_heating_min": 35, "pipe_below_min": 3}


def check_deice(block, where: str, errors: list[str]) -> None:
    """The deice block: known keys, each sourced; pipe_line_c [[outdoor, pipe], ...] with the outdoor ascending."""
    if block is None:
        return
    if not isinstance(block, dict):
        errors.append(f"{where}.deice: expected a mapping")
        return
    for k, v in block.items():
        if k not in DEICE_KEYS:
            errors.append(f"{where}.deice.{k}: unknown key (known: {', '.join(DEICE_KEYS)})")
            continue
        _sourced(v, f"{where}.deice.{k}", errors)
        val = value(v)
        if val is None:
            continue
        if k == "pipe_line_c":
            ok = isinstance(val, list) and len(val) >= 1 and all(
                isinstance(p, list) and len(p) == 2 and all(isinstance(x, (int, float)) for x in p) for p in val)
            if not ok:
                errors.append(f"{where}.deice.pipe_line_c: a list of [outdoor °C, pipe °C] points")
            elif [p[0] for p in val] != sorted({p[0] for p in val}):
                errors.append(f"{where}.deice.pipe_line_c: the outdoor temperatures must be ascending")
            elif any(b[1] < a[1] for a, b in zip(val, val[1:])):
                errors.append(f"{where}.deice.pipe_line_c: the pipe line must not fall as it gets warmer")
        elif not isinstance(val, (int, float)) or (k != "auto_force_below_outdoor_c" and val <= 0):
            errors.append(f"{where}.deice.{k}: a number" + ("" if k == "auto_force_below_outdoor_c" else " above 0"))


UNIT_HEATERS = ("expansion_vessel", "base_pan", "crankcase")
HEATER_KEYS = ("power_kw", "on_below_c", "off_above_c", "runs", "enabled_by", "modes")
MODE_KEYS = ("on_below_c", "off_above_c", "runs")
HEATER_RUNS = ("always", "compressor_off", "heating", "defrost")


def _check_switching(block: dict, keys: tuple, where: str, errors: list[str]) -> None:
    for k, v in block.items():
        if k not in keys:
            errors.append(f"{where}.{k}: unknown key (known: {', '.join(keys)})")
        elif k != "modes":
            _sourced(v, f"{where}.{k}", errors)
    on, off, runs = (value(block.get(k)) for k in ("on_below_c", "off_above_c", "runs"))
    if on is not None and off is not None and not (isinstance(on, (int, float)) and isinstance(off, (int, float))
                                                   and on <= off):
        errors.append(f"{where}: on_below_c and off_above_c numbers, on_below_c <= off_above_c")
    if runs is not None and runs not in HEATER_RUNS:
        errors.append(f"{where}.runs: one of {', '.join(HEATER_RUNS)}")


def check_unit_heaters(block, where: str, errors: list[str]) -> None:
    """The unit_heaters block (ADR-0010): per Unit heater its power (kW, null with a note when unknown: never counted
    as zero), the outdoor temperatures it switches on below and off above, when it runs and the HeishaMon topic that
    enables it; a heater with modes (the base-pan heater's types) has the switching per mode."""
    if block is None:
        return
    if not isinstance(block, dict):
        errors.append(f"{where}.unit_heaters: expected a mapping")
        return
    for name, h in block.items():
        w = f"{where}.unit_heaters.{name}"
        if name not in UNIT_HEATERS:
            errors.append(f"{w}: unknown heater (known: {', '.join(UNIT_HEATERS)})")
            continue
        if not isinstance(h, dict) or "power_kw" not in h:
            errors.append(f"{w}: needs power_kw (null with a note when unknown)")
            continue
        _check_switching(h, HEATER_KEYS, w, errors)
        modes = h.get("modes")
        if modes is not None:
            if not isinstance(modes, dict) or not modes:
                errors.append(f"{w}.modes: a mapping of modes")
                continue
            for mn, m in modes.items():
                if not isinstance(m, dict):
                    errors.append(f"{w}.modes.{mn}: expected a mapping")
                    continue
                _check_switching(m, MODE_KEYS, f"{w}.modes.{mn}", errors)
        elif value(h.get("on_below_c")) is None or value(h.get("runs")) is None:
            errors.append(f"{w}: needs on_below_c and runs (or modes)")


def deice_condition(doc: dict | None) -> dict:
    """The deice condition of a resolved Model (or a Series file): {key: value} for DEICE_KEYS, None when unknown; the
    J manual's minutes where a Series leaves them unknown (marked in 'fallback')."""
    block = (doc or {}).get("deice") or {}
    out = {k: value(block.get(k)) for k in DEICE_KEYS}
    out["fallback"] = sorted(k for k, v in DEICE_FALLBACK.items() if out[k] is None)
    for k in out["fallback"]:
        out[k] = DEICE_FALLBACK[k]
    return out


# The maximum frequency never decreases as it gets colder on an R410A or R32 Series; an R290 Series (the L) has its
# own step structure, its maximum may dip in the cold (the L7: 63 Hz at -10..-4 C below 68 Hz at -3..+4 C; owner,
# 15 Dec 2026). The maps manifest carries it per Model (frequency.max_monotonic) to the integration.
MONOTONIC_MAX_REFRIGERANTS = frozenset({"R410A", "R32"})


def max_monotonic(refrigerant: str | None) -> bool:
    """Whether the maximum frequency never decreases as it gets colder: R410A and R32 (and an unknown refrigerant)
    yes, R290 no."""
    return refrigerant is None or refrigerant in MONOTONIC_MAX_REFRIGERANTS


def check_frequency_limits(rows, grid: list, where: str, errors: list[str], monotonic: bool = True,
                           steps: bool = False) -> None:
    """The grid rows: one per point of the Series grid, min_hz and max_hz (null when unknown) with a source. With
    frequency_max_steps (steps=True) the maximum lives only in the steps: a row holds no max_hz (check_max_steps)."""
    if rows is None:
        return
    if not isinstance(rows, list) or [r.get("outdoor_c") for r in rows if isinstance(r, dict)] != list(grid):
        errors.append(f"{where}.frequency_limits: one row per point of the Series grid {grid}")
        return
    last = None
    for r in rows:                                     # grid ascending: warmer to the right
        for k in ("min_hz",) if steps else ("min_hz", "max_hz"):
            if k not in r:
                errors.append(f"{where}.frequency_limits at {r['outdoor_c']} °C: {k} missing (null when unknown)")
        if not r.get("source") and not r.get("note"):
            errors.append(f"{where}.frequency_limits at {r['outdoor_c']} °C: a source (or a note when unknown)")
        if (r.get("min_hz") is not None or r.get("max_hz") is not None) and not r.get("source"):
            errors.append(f"{where}.frequency_limits at {r['outdoor_c']} °C: a value needs a source")
        for ck in ("confidence", "min_hz_confidence", "max_hz_confidence", "min_stable_hz_confidence"):
            if ck in r and r[ck] not in ("high", "medium", "low"):
                errors.append(f"{where}.frequency_limits at {r['outdoor_c']} °C: {ck} must be high, medium or low")
        mn, mx, ms = r.get("min_hz"), r.get("max_hz"), r.get("min_stable_hz")
        if mn is not None and mx is not None and mn > mx:
            errors.append(f"{where}.frequency_limits at {r['outdoor_c']} °C: min_hz above max_hz")
        if ms is not None and ((mx is not None and ms > mx) or (mn is not None and ms < mn)):
            errors.append(f"{where}.frequency_limits at {r['outdoor_c']} °C: min_stable_hz outside min_hz..max_hz")
        if mx is not None:
            if monotonic and last is not None and mx > last[1]:
                errors.append(f"{where}.frequency_limits: max_hz {mx} at {r['outdoor_c']} °C above {last[1]} at "
                              f"{last[0]} °C (the maximum never decreases as it gets colder)")
            last = (r["outdoor_c"], mx)


def check_max_steps(steps, rows, where: str, errors: list[str], monotonic: bool = True) -> None:
    """frequency_max_steps: up_to_c ascending (the last null: everything warmer), max_hz never higher when warmer (R410A /
    R32: monotonic), a source per step. The maximum lives only in the steps (owner, 21 Dec 2026): a grid row with
    max_hz or max_hz_confidence next to them is refused; limits.resolve gives each row its step's maximum."""
    if steps is None:
        return
    if not isinstance(steps, list) or not steps:
        errors.append(f"{where}.frequency_max_steps: a list of steps")
        return
    prev_t, prev_hz = None, None
    for i, st in enumerate(steps):
        t, hz = (st or {}).get("up_to_c"), (st or {}).get("max_hz")
        if hz is None and t is None and i == len(steps) - 1 and i > 0:
            if not st.get("source") and not st.get("note"):
                errors.append(f"{where}.frequency_max_steps[{i}]: a note (the maximum unknown here)")
            continue                                   # the warmest step unknown: null
        if not isinstance(hz, (int, float)):
            errors.append(f"{where}.frequency_max_steps[{i}]: max_hz missing (null only on the last step)")
            continue
        if not st.get("source"):
            errors.append(f"{where}.frequency_max_steps[{i}]: a source")
        if st.get("confidence") not in (None, "high", "medium", "low"):
            errors.append(f"{where}.frequency_max_steps[{i}]: confidence must be high, medium or low")
        if t is None and i != len(steps) - 1:
            errors.append(f"{where}.frequency_max_steps[{i}]: up_to_c null only on the last (warmest) step")
        if t is not None and prev_t is not None and t <= prev_t:
            errors.append(f"{where}.frequency_max_steps[{i}]: up_to_c must rise")
        if monotonic and prev_hz is not None and hz is not None and hz > prev_hz:
            errors.append(f"{where}.frequency_max_steps[{i}]: max_hz above the colder step's")
        prev_t, prev_hz = t, hz
    if steps[-1].get("up_to_c") is not None:
        errors.append(f"{where}.frequency_max_steps: the last step needs up_to_c: null (everything warmer)")
    for r in rows or []:
        for k in ("max_hz", "max_hz_confidence"):
            if isinstance(r, dict) and k in r:
                errors.append(f"{where}.frequency_limits at {r.get('outdoor_c')} °C: {k} next to frequency_max_steps "
                              "(the maximum lives only in the steps)")


VERIFIED_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def check_verified(m: dict, where: str, errors: list[str]) -> None:
    """A Model file holds Verified limits only (ADR-0011): every frequency_limits row and frequency_max_steps entry
    carries `verified: <YYYY-MM-DD>`, the day the owner signed it off; a limit not verified yet is a Proposal in the
    Series' Frequency log."""
    for key, at in (("frequency_limits", "outdoor_c"), ("frequency_max_steps", "up_to_c")):
        for i, r in enumerate(m.get(key) or []):
            if not isinstance(r, dict):
                continue
            v = r.get("verified")
            if not (isinstance(v, str) and VERIFIED_DATE.fullmatch(v)):
                errors.append(f"{where}.{key}[{i}] ({at} {r.get(at)}): verified: <YYYY-MM-DD> missing (a limit not "
                              "verified yet is a Proposal in the Series' Frequency log, ADR-0011)")


TP_SOURCE_KEYS = {"panasonic": ("name", "document", "outdoor_c", "water_c", "conditions", "source"),
                  "keymark": ("subtype", "certificate", "certified", "unit", "url", "fetched", "source"),
                  "tested": ("document", "tested", "url", "standard", "source")}
TP_KEYMARK_KEYS = ("standard", "climate", "application", "bin", "cop", "min_load")


def check_table_points(tp, where: str, errors: list[str]) -> None:
    """The table_points section (ADR-0006): sources with their reference, every point with a known source, positive
    heat and electricity, a Panasonic point on its table's axes, a KEYMARK point with its bin and a reason when it is
    marked min_load (the unit at its lowest setting), at most one reference table."""
    if tp is None:
        return
    w = f"{where}: table_points"
    if not isinstance(tp, dict) or not isinstance(tp.get("sources"), list) or not isinstance(tp.get("points"), list):
        errors.append(f"{w}: needs sources and points (lists)")
        return
    srcs = {}
    for i, s in enumerate(tp["sources"]):
        kind = s.get("kind") if isinstance(s, dict) else None
        if kind not in TP_SOURCE_KEYS or not s.get("id"):
            errors.append(f"{w}.sources[{i}]: needs an id and kind panasonic, keymark or tested")
            continue
        if s["id"] in srcs:
            errors.append(f"{w}.sources[{i}]: duplicate id {s['id']!r}")
        srcs[s["id"]] = s
        for k in TP_SOURCE_KEYS[kind]:
            if s.get(k) in (None, ""):
                errors.append(f"{w}.sources[{i}] ({s['id']}): {k} missing")
    if sum(1 for s in srcs.values() if s.get("kind") == "panasonic" and s.get("reference_table") is True) > 1:
        errors.append(f"{w}: more than one Panasonic source with reference_table: true")
    for i, p in enumerate(tp["points"]):
        s = srcs.get(p.get("src")) if isinstance(p, dict) else None
        if s is None:
            errors.append(f"{w}.points[{i}]: src {p.get('src') if isinstance(p, dict) else p!r} is not a source id")
            continue
        if not all(isinstance(p.get(k), (int, float)) for k in ("outdoor_c", "water_c", "heat_kw", "elec_kw")) \
                or not (p["heat_kw"] > 0 and p["elec_kw"] > 0):
            errors.append(f"{w}.points[{i}]: outdoor_c, water_c and positive heat_kw, elec_kw needed")
            continue
        if s["kind"] == "tested":
            if not isinstance(p.get("cop"), (int, float)) or abs(p["heat_kw"] / p["cop"] - p["elec_kw"]) > 0.01 * p["elec_kw"] + 1e-3:
                errors.append(f"{w}.points[{i}]: elec_kw is not heat_kw / cop")
            if not isinstance(p.get("part_load"), bool):
                errors.append(f"{w}.points[{i}]: part_load (true / false) missing")
        elif s["kind"] == "panasonic":
            if p["outdoor_c"] not in (s.get("outdoor_c") or []) or p["water_c"] not in (s.get("water_c") or []):
                errors.append(f"{w}.points[{i}]: not on the axes of its table {s['id']}")
        else:
            miss = [k for k in TP_KEYMARK_KEYS if p.get(k) is None]
            if miss:
                errors.append(f"{w}.points[{i}]: {', '.join(miss)} missing")
            elif abs(p["heat_kw"] / p["cop"] - p["elec_kw"]) > 0.01 * p["elec_kw"] + 1e-3:
                errors.append(f"{w}.points[{i}]: elec_kw is not heat_kw / cop")
            if p.get("min_load") is True and not p.get("reason"):
                errors.append(f"{w}.points[{i}]: min_load needs a reason")


def validate(directory: str = DIR) -> list[str]:
    """Every problem in the hardware files (empty: all fine)."""
    errors: list[str] = []
    try:
        series, models = load_series(directory), load_models(directory)
        raw = load_model_files(directory)
    except ConfigError as err:
        return [str(err)]
    for sid, s in series.items():
        w = f"series/{sid}.yaml"
        if s.get("series") != sid:
            errors.append(f"{w}: series: must be {sid!r} (the file name)")
        if not s.get("name"):
            errors.append(f"{w}: name missing")
        grid = s.get("frequency_grid_outdoor_c")
        if not isinstance(grid, list) or not grid or grid != sorted(set(grid)):
            errors.append(f"{w}: frequency_grid_outdoor_c must be an ascending list")
        _check_block(s, ("refrigerant", "compressor", "constants", "plate_hex", "refrigerant_charge_kg", "deice_rule",
                         "compressor_datasheet", "fan_curve", "pump", "tank_max_c"), w, errors)
        check_deice(s.get("deice"), w, errors)
        tank = value(s.get("tank_max_c"))
        if tank is not None and not (isinstance(tank, (int, float)) and 40 <= tank <= 75):
            errors.append(f"{w}: tank_max_c: a tank temperature of 40 to 75 °C")
        check_unit_heaters(s.get("unit_heaters"), w, errors)
        if value(s.get("refrigerant")) not in RF.FLUIDS:
            errors.append(f"{w}: refrigerant {value(s.get('refrigerant'))!r} has no file in hardware/refrigerants")
        for k in (s.get("constants") or {}):
            if k not in CONSTANT_NAMES:
                errors.append(f"{w}: constants.{k} is not a known hardware constant")
        for code in s.get("models") or []:
            if code not in models:
                errors.append(f"{w}: model {code} has no file in hardware/models")
    check_aliases(models, directory, errors)
    for code, m in models.items():
        w = f"models/{code}.yaml"
        if m.get("code") != code:
            errors.append(f"{w}: code: must be {code!r} (the file name)")
        s = series.get(m.get("series"))
        if s is None:
            errors.append(f"{w}: series {m.get('series')!r} has no file in hardware/series")
            continue
        if code not in (s.get("models") or []):
            errors.append(f"{w}: not listed in series/{m['series']}.yaml models")
        _check_block(m, ("capacity_kw", "fan_rated_rpm", "refrigerant_charge_kg", "refrigerant", "constants",
                         "plate_hex", "backup_heater", "pump", "reference_table", "max_input_kw",
                         "max_current_a", "current_limit_a", "fan_cooling_rpm", "en14511_a2w35_heat_kw", "en14511_a2w35_cop",
                         "standby_power_w"), w, errors)
        sbw = m.get("standby_power_w")
        if sbw is not None and not (isinstance(value(sbw), (int, float)) and value(sbw) > 0
                                    and isinstance(sbw, dict) and sbw.get("confidence") == "low"):
            errors.append(f"{w}: standby_power_w: a stand-in (ADR-0010 amendment): a positive value with its source and "
                          "confidence: low")
        if sbw is not None and any(s.get("kind") == "keymark" for s in (m.get("table_points") or {}).get("sources") or []):
            errors.append(f"{w}: standby_power_w: only for a Model without a KEYMARK certificate (the certificate's P_SB wins)")
        for k, where in (("heishamon_codes", "heishamon_models.yaml"), ("top92_labels", "heishamon_models.yaml"),
                         ("table_points", "hw/data/panasonic, hw/data/keymark and hw/data/tested"),
                         ("keymark_exclusions", "hw/data/keymark/subtypes.yaml"),
                         ("keymark_corrections", "hw/data/keymark/subtypes.yaml")):
            if k in raw.get(code, {}):
                errors.append(f"{w}: {k}: lives in {where}, not in the Model file (ADR-0011)")
        check_deice(m.get("deice"), w, errors)
        fl = value((m.get("pump") or {}).get("duty_floor"))
        if fl is not None and (not isinstance(fl, int) or not 0 < fl < 255):
            errors.append(f"{w}: pump.duty_floor: a max pump duty (an integer 1..254)")
        check_unit_heaters(m.get("unit_heaters"), w, errors)
        if "refrigerant" in m and value(m["refrigerant"]) != value(s.get("refrigerant")):
            errors.append(f"{w}: warning: refrigerant differs from its Series (another Series?)")
        for k in (m.get("constants") or {}):
            if k not in CONSTANT_NAMES:
                errors.append(f"{w}: constants.{k} is not a known hardware constant")
        for k in m.get("own_fit") or []:
            if k not in CONSTANT_NAMES:
                errors.append(f"{w}: own_fit {k} is not a known hardware constant")
        mono = max_monotonic(value(m.get("refrigerant")) or value(s.get("refrigerant")))
        check_frequency_limits(m.get("frequency_limits"), s.get("frequency_grid_outdoor_c") or [], w, errors, mono,
                               bool(m.get("frequency_max_steps")))
        check_max_steps(m.get("frequency_max_steps"), m.get("frequency_limits"), w, errors, mono)
        check_verified(m, w, errors)
        check_table_points(m.get("table_points"), w, errors)
    return errors


def panasonic_tables(doc: dict | None) -> list[dict]:
    """The Panasonic tables of one Model file's table_points (ADR-0006) as grids (W; None outside), each with its source entry ('entry')."""
    tp = (doc or {}).get("table_points") or {}
    out = []
    for s in tp.get("sources") or []:
        if s.get("kind") != "panasonic":
            continue
        xs, ys = list(s["outdoor_c"]), list(s["water_c"])
        cap = [[None] * len(ys) for _ in xs]
        pin = [[None] * len(ys) for _ in xs]
        for p in tp.get("points") or []:
            if p.get("src") == s["id"]:
                i, j = xs.index(p["outdoor_c"]), ys.index(p["water_c"])
                cap[i][j], pin[i][j] = round(p["heat_kw"] * 1000), round(p["elec_kw"] * 1000)
        out.append({"entry": s, "name": s["name"], "source": s["source"], "outdoor": xs, "water": ys, "cap": cap,
                    "pin": pin})
    return out


def _code_key(s) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(s).upper())


def _heishamon(directory: str = DIR) -> dict:
    return _load(os.path.join(directory, "heishamon_models.yaml")) or {}


def heishamon_entries(directory: str = DIR) -> list[dict]:
    """HeishaMon's model table (heishamon_models.yaml models): one entry per HeishaMon index."""
    return [h for h in _heishamon(directory).get("models") or [] if isinstance(h, dict)]


def aliases(directory: str = DIR) -> dict[str, list[str]]:
    """{Model code: other unit codes HeishaMon may report that are this Model} (heishamon_models.yaml aliases, e.g.
    the 1-phase MXC09H3E5 taken as the MXC09H3E8; a Model not in HeishaMon's table yet by its own code)."""
    out: dict[str, list[str]] = {}
    for a in _heishamon(directory).get("aliases") or []:
        if isinstance(a, dict) and a.get("model"):
            out.setdefault(a["model"], []).extend(c for c in a.get("codes") or [] if c)
    return out


def top92_labels(code: str, directory: str = DIR) -> list[str]:
    """The labels of HeishaMon's entries for this Model (outdoor_code = the Model), in index order, each once."""
    out: list[str] = []
    for h in heishamon_entries(directory):
        if h.get("outdoor_code") == code and h.get("top92_label") and h["top92_label"] not in out:
            out.append(h["top92_label"])
    return out


def alias_owner(models: dict | None = None, directory: str = DIR) -> dict[str, str]:
    """{code as HeishaMon may report it: Model code} from heishamon_models.yaml aliases."""
    out: dict[str, str] = {}
    for code, cs in aliases(directory).items():
        for c in cs:
            out.setdefault(_code_key(c), code)
    return out


def check_aliases(models: dict, directory: str, errors: list[str]) -> None:
    """heishamon_models.yaml aliases: each {model: a Model file, codes: a list of codes, source}; a code claimed once."""
    seen: dict[str, str] = {}
    for i, a in enumerate(_heishamon(directory).get("aliases") or []):
        w = f"heishamon_models.yaml aliases[{i}]"
        if not isinstance(a, dict) or a.get("model") not in models:
            errors.append(f"{w}: model must name a Model file")
            continue
        cs = a.get("codes")
        if not isinstance(cs, list) or not cs or not all(isinstance(c, str) and c for c in cs):
            errors.append(f"{w}: codes: a list of model codes")
            continue
        if not a.get("source"):
            errors.append(f"{w}: no source")
        for c in cs:
            other = seen.setdefault(_code_key(c), a["model"])
            if other != a["model"]:
                errors.append(f"{w}: {c} is also claimed by {other}")
