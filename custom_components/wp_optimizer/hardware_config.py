"""The hardware files and the fitted model (ADR-0001, ADR-0002, ADR-0004).

hardware/series/<id>.yaml    one Series: refrigerant, compressor, the outdoor-temperature grid of the frequency limits
                             and the constants its Models share (each value with its source)
hardware/models/<code>.yaml  one Model: what differs from its Series (a Model overrides its Series one level deep),
                             capacity, charge, backup heater, frequency limits on the Series grid, reference points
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
        _check_block(s, ("refrigerant", "compressor", "constants", "plate_hex", "refrigerant_charge_kg"), w, errors)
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
        if "refrigerant" in m and value(m["refrigerant"]) != value(s.get("refrigerant")):
            errors.append(f"{w}: warning: refrigerant differs from its Series (another Series?)")
        for k in (m.get("constants") or {}):
            if k not in RF.PARAMS and k not in RF.LEGACY_NAMES.values():
                errors.append(f"{w}: constants.{k} is not a cycle-model parameter")
        for k in m.get("own_fit") or []:
            if k not in RF.PARAMS:
                errors.append(f"{w}: own_fit {k} is not a cycle-model parameter")
        check_frequency_limits(m.get("frequency_limits"), s.get("frequency_grid_outdoor_c") or [], w, errors)
        for i, r in enumerate(m.get("reference_points") or []):
            if not r.get("source"):
                errors.append(f"{w}: reference_points[{i}] needs a source")
    return errors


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

    @property
    def ok(self) -> bool:
        return self.params is not None

    @property
    def header(self) -> dict:
        return self.doc.get("header") or {}

    def issue_url_for(self, model: str | None, version: str | None) -> str:
        return issue_url(self.problems, self.doc, model, version)

    def for_model(self, code: str | None) -> tuple[str, dict] | None:
        """(Series id, spec) for a Model code (e.g. MDC05J3E5) the fitted model covers, or None. spec: 'params' (the
        Model's parameter set), 'newton', 'source', 'model' (the resolved Model file)."""
        if not self.ok or not code or code not in self.models:
            return None
        sid = self.models[code].get("series")
        if sid not in (self.doc.get("series") or []):
            return None
        return sid, {"params": RF.for_hw(self.params, code), "newton": self.params["_newton"],
                     "source": self.header.get("description") or "",
                     "model": resolve(self.models[code], self.series[sid])}
