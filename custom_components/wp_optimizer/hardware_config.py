"""The hardware files and the fitted model (ADR-0001, ADR-0002, ADR-0004).

hardware/series/<id>.yaml    one Series: refrigerant, compressor, the outdoor-temperature grid of the frequency limits,
                             the constants its Models share and the service manual's deice condition (each value with
                             its source)
hardware/models/<code>.yaml  one Model: what differs from its Series (a Model overrides its Series one level deep),
                             capacity, charge, backup heater, frequency limits on the Series grid, and its table
                             points (table_points: the Panasonic capacity table and the HP KEYMARK declared points,
                             each with its source; ADR-0006)
hardware/refrigerants/       one file per refrigerant (cycle_model.py reads them)
hardware/fitted_model.yaml   the one parameter set of the cycle model, fitted jointly by the model build on all public
                             MID-metered units; generated, never edited by hand

A value is a mapping {value: ..., source: "..."}; an unknown value is {value: null, note: "..."}. validate() checks
the schema, the Series grid, the maximum frequency (never lower when colder) and a source per value; the integration
refuses a fitted model that does not match the files or the code (check_fitted) and falls back to the reference
tables. Pure Python, no Home Assistant: the model build (tools/modelbuild) reads the same files."""
from __future__ import annotations

import os
import re
from urllib.parse import urlencode

from . import cycle_model as RF
from . import simple_model as SM
from .config import ConfigError, load as _load

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hardware")
FITTED_MODEL_FORMAT = 1            # the fitted model file's layout this code reads (header.format)
GRID_KEYS = ("outdoor_c", "min_hz", "max_hz")
ISSUE_URL = "https://github.com/Heronimonimo/HeishaOpt/issues/new"
HW_ALIAS = dict(RF.LEGACY_HARDWARE)  # the model build's old hardware labels (L9 → WDG09LE5)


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


def load_models(directory: str = DIR) -> dict[str, dict]:
    return _dir("models", directory)


def load_fitted_model(directory: str = DIR) -> dict:
    return _yaml(os.path.join(directory, "fitted_model.yaml"))


def load_simple_model(directory: str = DIR) -> dict:
    return _yaml(os.path.join(directory, "simple_model.yaml"))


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
    """The cycle model's constants of one Series or Model file (its own values only, not inherited)."""
    out = {k: value(v) for k, v in (doc.get("constants") or {}).items() if value(v) is not None}
    if with_refrigerant and value(doc.get("refrigerant")):
        out["_fluid"] = value(doc["refrigerant"])
    area = plate_area_m2(doc.get("plate_hex"))
    if area is not None:
        out["plate_hex_area_m2"] = area
    return out


def register_all(directory: str = DIR) -> tuple[dict, dict]:
    """Register every Series and Model in the cycle model (a Model with its own constants and its Series link)."""
    series, models = load_series(directory), load_models(directory)
    for sid, s in series.items():
        RF.register_hardware(sid, constants(s))
    for code, m in models.items():
        RF.register_hardware(code, constants(m), series=m.get("series"))
    return series, models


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


def deice_condition(doc: dict | None) -> dict:
    """The deice condition of a resolved Model (or a Series file): {key: value} for DEICE_KEYS, None when unknown; the
    J manual's minutes where a Series leaves them unknown (marked in 'fallback')."""
    block = (doc or {}).get("deice") or {}
    out = {k: value(block.get(k)) for k in DEICE_KEYS}
    out["fallback"] = sorted(k for k, v in DEICE_FALLBACK.items() if out[k] is None)
    for k in out["fallback"]:
        out[k] = DEICE_FALLBACK[k]
    return out


def deice_line(cond: dict, t_out: float) -> float | None:
    """The outdoor pipe temperature below which a defrost is due at this (real) outdoor temperature: linear between the
    points of pipe_line_c, flat beyond its ends. None without a line."""
    pts = cond.get("pipe_line_c") if cond else None
    if not pts:
        return None
    if t_out <= pts[0][0]:
        return float(pts[0][1])
    if t_out >= pts[-1][0]:
        return float(pts[-1][1])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= t_out <= x1:
            return y0 + (y1 - y0) * (t_out - x0) / (x1 - x0)
    return float(pts[-1][1])


def check_frequency_limits(rows, grid: list, where: str, errors: list[str]) -> None:
    if rows is None:
        return
    if not isinstance(rows, list) or [r.get("outdoor_c") for r in rows if isinstance(r, dict)] != list(grid):
        errors.append(f"{where}.frequency_limits: one row per point of the Series grid {grid}")
        return
    last = None
    for r in rows:                                     # grid ascending: warmer to the right
        for k in ("min_hz", "max_hz"):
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
            if last is not None and mx > last[1]:
                errors.append(f"{where}.frequency_limits: max_hz {mx} at {r['outdoor_c']} °C above {last[1]} at "
                              f"{last[0]} °C (the maximum never decreases as it gets colder)")
            last = (r["outdoor_c"], mx)


def check_max_steps(steps, rows, where: str, errors: list[str]) -> None:
    """frequency_max_steps: up_to_c ascending (the last null: everything warmer), max_hz never higher when warmer, a
    source per step, and the grid rows' max_hz equal to the steps at their outdoor_c (flat between the steps)."""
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
        if prev_hz is not None and hz is not None and hz > prev_hz:
            errors.append(f"{where}.frequency_max_steps[{i}]: max_hz above the colder step's")
        prev_t, prev_hz = t, hz
    if steps[-1].get("up_to_c") is not None:
        errors.append(f"{where}.frequency_max_steps: the last step needs up_to_c: null (everything warmer)")
    for r in rows or []:
        g, mx = r.get("outdoor_c"), r.get("max_hz")
        want = next((st.get("max_hz") for st in steps if st.get("up_to_c") is None or g <= st["up_to_c"]), None)
        if (mx is None) != (want is None) or (mx is not None and abs(mx - want) > 1e-6):
            errors.append(f"{where}.frequency_limits at {g} °C: max_hz {mx} differs from frequency_max_steps ({want})")


TP_SOURCE_KEYS = {"panasonic": ("name", "document", "outdoor_c", "water_c", "conditions", "source"),
                  "keymark": ("subtype", "certificate", "certified", "unit", "url", "fetched", "source")}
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
            errors.append(f"{w}.sources[{i}]: needs an id and kind panasonic or keymark")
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
        if s["kind"] == "panasonic":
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
        _check_block(s, ("refrigerant", "compressor", "constants", "plate_hex", "refrigerant_charge_kg", "deice_rule"), w, errors)
        check_deice(s.get("deice"), w, errors)
        if value(s.get("refrigerant")) not in RF.FLUIDS:
            errors.append(f"{w}: refrigerant {value(s.get('refrigerant'))!r} has no file in hardware/refrigerants")
        for k in (s.get("constants") or {}):
            if k not in RF.PARAMS and k not in RF.LEGACY_NAMES.values():
                errors.append(f"{w}: constants.{k} is not a cycle-model parameter")
        for code in s.get("models") or []:
            if code not in models:
                errors.append(f"{w}: model {code} has no file in hardware/models")
    owners = alias_owner(models)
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
                         "plate_hex", "backup_heater", "pump", "reference_table", "heishamon_codes"), w, errors)
        hm = value(m.get("heishamon_codes"))
        if hm is not None and (not isinstance(hm, list) or not all(isinstance(c, str) and c for c in hm)):
            errors.append(f"{w}: heishamon_codes: a list of model codes")
        for c in hm or []:
            other = owners.get(_code_key(c))
            if other not in (None, code):
                errors.append(f"{w}: heishamon_codes {c} is also claimed by models/{other}.yaml")
        check_deice(m.get("deice"), w, errors)
        if "refrigerant" in m and value(m["refrigerant"]) != value(s.get("refrigerant")):
            errors.append(f"{w}: warning: refrigerant differs from its Series (another Series?)")
        for k in (m.get("constants") or {}):
            if k not in RF.PARAMS and k not in RF.LEGACY_NAMES.values():
                errors.append(f"{w}: constants.{k} is not a cycle-model parameter")
        for k in m.get("own_fit") or []:
            if k not in RF.PARAMS:
                errors.append(f"{w}: own_fit {k} is not a cycle-model parameter")
        check_frequency_limits(m.get("frequency_limits"), s.get("frequency_grid_outdoor_c") or [], w, errors)
        check_max_steps(m.get("frequency_max_steps"), m.get("frequency_limits"), w, errors)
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


def alias_owner(models: dict) -> dict[str, str]:
    """{code as HeishaMon may report it: Model code} from the Model files' heishamon_codes (e.g. the 1-phase
    MXC09H3E5, taken as the MXC09H3E8)."""
    out: dict[str, str] = {}
    for code, m in models.items():
        for c in value(m.get("heishamon_codes")) or []:
            out.setdefault(_code_key(c), code)
    return out


def model_for_report(raw: str | None, models: dict) -> str | None:
    """The Model whose heishamon_codes appear in a HeishaMon model string (e.g. 'WH-MXC09H3E5'), the longest match;
    None when none does. reference_tables.lookup (the table keys) is tried first; this covers the codes that have no
    table or Model file of their own."""
    if not raw:
        return None
    s = _code_key(raw)
    hits = [(k, code) for k, code in alias_owner(models).items() if k and k in s]
    return max(hits, key=lambda h: len(h[0]))[1] if hits else None


def check_fitted(fm: dict, series: dict, models: dict) -> list[str]:
    """Why the fitted model does not match the hardware files or this code (empty: it matches)."""
    problems = []
    head = fm.get("header") or {}
    if head.get("format") != FITTED_MODEL_FORMAT:
        problems.append(f"format {head.get('format')!r}, this code reads format {FITTED_MODEL_FORMAT}")
    for sid in fm.get("series") or []:
        if sid not in series:
            problems.append(f"series {sid!r} unknown (no hardware/series file)")
        elif value(series[sid].get("refrigerant")) not in RF.FLUIDS:
            problems.append(f"series {sid!r}: refrigerant {value(series[sid].get('refrigerant'))!r} unknown")
    params = fm.get("parameters") or {}
    missing = sorted(k for k in RF.PARAMS if k not in params and k not in RF.OPTIONAL_PARAMS)
    unknown = sorted(k for k in params if k not in RF.PARAMS)
    if missing:
        problems.append("missing parameters: " + ", ".join(missing[:8]) + (" …" if len(missing) > 8 else ""))
    if unknown:
        problems.append("unknown parameters: " + ", ".join(unknown[:8]) + (" …" if len(unknown) > 8 else ""))
    for hw, entries in (fm.get("per_hardware") or {}).items():
        if hw not in series and hw not in models:
            problems.append(f"per_hardware {hw!r}: no such Series or Model")
        for k in entries or {}:
            if k not in RF.PARAMS:
                problems.append(f"per_hardware {hw!r}: unknown parameter {k}")
    return problems


def fitted_parameters(fm: dict) -> dict:
    """The fitted model as one cycle-model parameter set ("name@hw" for the per-hardware sizes; '_newton' as fitted)."""
    p = {**RF.defaults(), **(fm.get("parameters") or {})}
    for hw, entries in (fm.get("per_hardware") or {}).items():
        for k, v in (entries or {}).items():
            p[f"{k}@{hw}"] = v
    p["_newton"] = bool((fm.get("solver") or {}).get("newton", True))
    return p


def issue_url(problems: list[str], fm: dict, model: str | None, version: str | None) -> str:
    """A prefilled GitHub issue (the "Fitted model mismatch" form) for a refused fitted model: versions, Model and the
    mismatch only (no entity names, no location)."""
    head = fm.get("header") or {}
    q = {"template": "fitted_model_mismatch.yml", "title": f"Fitted model refused ({model or 'unknown model'})",
         "labels": "needs-triage", "integration_version": version or "?",
         "fitted_model": f"round {head.get('fit_round')}, {head.get('date')}, code {head.get('code_version')}, "
                         f"format {head.get('format')}",
         "model": model or "unknown", "mismatch": "\n".join(problems)}
    return ISSUE_URL + "?" + urlencode(q)


class FittedModel:
    """The integration's view: the fitted model if it matches the files and the code, else the refusal."""

    def __init__(self, directory: str = DIR) -> None:
        self.problems: list[str] = []
        self.doc: dict = {}
        try:
            self.series, self.models = register_all(directory)
            self.doc = load_fitted_model(directory)
            self.problems = check_fitted(self.doc, self.series, self.models)
        except (ConfigError, OSError, KeyError, TypeError, ValueError) as err:
            self.series, self.models = getattr(self, "series", {}), getattr(self, "models", {})
            self.problems = [f"unreadable: {err}"]
        self.params = fitted_parameters(self.doc) if not self.problems else None
        # the Simple model (ADR-0008) for the Models in hardware/simple_model.yaml; a bad file: those keep the Cycle model
        self.simple_doc: dict = {}
        self.simple_problems: list[str] = []
        try:
            self.simple_doc = load_simple_model(directory)
            self.simple_problems = SM.validate(self.simple_doc, self.models)
        except (ConfigError, OSError, KeyError, TypeError, ValueError) as err:
            self.simple_problems = [f"unreadable: {err}"]
        if self.simple_problems:
            self.simple_doc = {}

    @property
    def ok(self) -> bool:
        return self.params is not None

    @property
    def header(self) -> dict:
        return self.doc.get("header") or {}

    def issue_url_for(self, model: str | None, version: str | None) -> str:
        return issue_url(self.problems, self.doc, model, version)

    @property
    def simple_header(self) -> dict:
        return self.simple_doc.get("header") or {}

    def simple_covers(self, code: str | None) -> bool:
        return bool(code) and code in (self.simple_doc.get("models") or {}) and code in self.models

    def for_model(self, code: str | None, simple: bool = True) -> tuple[str, dict] | None:
        """(Series id, spec) for a Model code (e.g. MDC05J3E5) the unit model covers, or None. spec: 'params' (the
        Model's parameter set), 'newton', 'source', 'model' (the resolved Model file), 'kind' ("simple": the Simple
        model of hardware/simple_model.yaml, used for its Models unless simple=False; else "cycle": the fitted Cycle
        model), 'version' (fit round/date/code: the Daily values of the unit factors carry it)."""
        if simple and self.simple_covers(code):
            sid = self.models[code].get("series")
            h = self.simple_header
            return sid, {"params": SM.params_for(self.simple_doc, code), "newton": True, "kind": "simple",
                         "source": h.get("description") or "",
                         "version": f"simple {h.get('fit_round', '?')}/{h.get('date', '?')}/{h.get('code_version', '?')}",
                         "model": resolve(self.models[code], self.series[sid]) if sid in self.series else self.models[code]}
        if not self.ok or not code or code not in self.models:
            return None
        sid = self.models[code].get("series")
        if sid not in (self.doc.get("series") or []):
            return None
        h = self.header
        return sid, {"params": RF.for_hw(self.params, code), "newton": self.params["_newton"], "kind": "cycle",
                     "version": f"{h.get('fit_round', '?')}/{h.get('date', '?')}/{h.get('code_version', '?')}",
                     "source": h.get("description") or "",
                     "model": resolve(self.models[code], self.series[sid])}
