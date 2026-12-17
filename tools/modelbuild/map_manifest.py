"""Write the integration's maps/manifest.json (ADR-0009): per Model everything the integration needs at runtime.

A Model in the manifest is Supported (a map: HeishaOpt plans for it, shadow mode); one that is not, is Unsupported.
Per entry:
  code, model, series      the Model (outdoor / monobloc code) and its Series
  state                    "steerable" (the minimum and maximum verified at every grid point: mode on allowed) or
                           "supported" (shadow only) (ADR-0011 decision 13; limits.state)
  heishamon                the HeishaMon entries that are this Model (TOP92 bytes, label, kW): several names can share
                           one map (hardware/heishamon_models.yaml: outdoor_code or same_as)
  aliases                  other unit codes that are this Model (heishamon_models.yaml aliases)
  map                      version, file, raw URL pinned to a commit of the `maps` branch, size, SHA-256
  frequency                grid (the unit's own outdoor reading), the Model's rows and steps as a Unit uses them
                           (limits.resolve: verified, proposed or fitted, each value with its origin), Series rows
  operating_range          heating and cooling: outdoor, outlet, pump flow
  pump                     duty_floor: the lowest max pump duty that changes anything (the pump calibration starts there)
  deice                    the service manual's defrost condition (the HeishaMon defrost guard's rules)
  refrigerant              its name and saturation temperature polynomial (the water-sensor check's physics bound)
  oem_validated, user_validated   labels only (true / false): validated on OEM data / on users' own units; the
                           evidence stays in config/map_validation.yaml; they gate nothing

Read from the maps branch's index.json (the maps index, publish_maps.py) and the hardware files.

Usage: python -m tools.modelbuild.map_manifest --maps <maps branch checkout> --commit <sha> [--out <path>]"""
from __future__ import annotations

import argparse
import json
import os

from . import core

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT = os.path.join(REPO, "custom_components", "wp_optimizer", "maps", "manifest.json")
VALIDATION = os.path.join(HERE, "config", "map_validation.yaml")
RAW = "https://raw.githubusercontent.com/Heronimonimo/HeishaOpt/{sha}/{path}"
LIMIT_KEYS = ("outdoor_c", "min_hz", "max_hz", "min_stable_hz", "confidence", "min_hz_confidence",
              "max_hz_confidence", "min_stable_hz_confidence")
STEP_KEYS = ("up_to_c", "max_hz", "confidence")
MIN_MAX_POINTS = 3          # max_hz at this many grid points at least, without frequency_max_steps


def has_frequency_limits(code: str) -> bool:
    """The Model's maximum frequency is known (verified, proposed or fitted: limits.resolve): steps, or max_hz at
    MIN_MAX_POINTS grid points or more (the rule for a Model in the manifest; docs/supported-models.md shows it too)."""
    from . import limits as LIM
    return LIM.has_maximum(LIM.resolve(code), MIN_MAX_POINTS)


def _plain(v):
    """A file value without its sources: {value, source} → value, source/note keys dropped, recursively."""
    if isinstance(v, dict):
        if "value" in v:
            return _plain(v["value"])
        return {k: _plain(x) for k, x in v.items() if k not in ("source", "note", "sources")}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def _rows(rows, keys) -> list[dict] | None:
    if not rows:
        return None
    return [{k: r[k] for k in keys if k in r} for r in rows if isinstance(r, dict)]


def _tsat_poly(fluid: str | None) -> dict | None:
    """The refrigerant's saturation temperature (°C) as a polynomial in ln(p MPa) (hardware/refrigerants/<fluid>.yaml)."""
    HC, cfg = core.load_module("hardware_config"), core.load_module("config")
    path = os.path.join(HC.DIR, "refrigerants", f"{fluid}.yaml")
    if not fluid or not os.path.exists(path):
        return None
    d = cfg.load(path)["saturation_temperature_by_log_pressure"]
    return {"scale": float(d["scale"]), "coefficients": [float(x) for x in d["coefficients"]]}


def _standby(m: dict) -> dict | None:
    """The declared power without the compressor running (HP KEYMARK, EN 14825; table_points / hw/keymark_data.AUX_POWER), kW:
    standby (p_sb), thermostat-off (p_to: on, compressor stopped, the pump as tested), off mode, crankcase heater."""
    for s in (m.get("table_points") or {}).get("sources") or []:
        if s.get("kind") == "keymark" and s.get("p_sb_w") is not None:
            return {k[:-2] + "_kw": round(float(s[k]) / 1000.0, 4) for k in ("p_sb_w", "p_to_w", "p_off_w", "p_ck_w")
                    if s.get(k) is not None}
    sb = core.load_module("hardware_config").value(m.get("standby_power_w"))   # a stand-in (ADR-0010 amendment)
    return {"p_sb_kw": round(float(sb) / 1000.0, 4)} if isinstance(sb, (int, float)) and sb > 0 else None


def _pump(m: dict) -> dict | None:
    """The Model's pump facts the integration uses (Model file pump.duty_floor); None when none is known."""
    HC = core.load_module("hardware_config")
    fl = HC.value((m.get("pump") or {}).get("duty_floor"))
    return {"duty_floor": int(fl)} if fl is not None else None


def _heater_kw(res: dict) -> float | None:
    """The backup heater's largest stage, kW (Model file backup_heater.stages_kw); None when unknown."""
    HC = core.load_module("hardware_config")
    st = HC.value((res.get("backup_heater") or {}).get("stages_kw"))
    return float(max(st)) if st else None


def entry(code: str, m: dict, s: dict, hm: list[dict], mp: dict, sha: str, val: dict) -> dict:
    from . import limits as LIM
    HC = core.load_module("hardware_config")
    lim = LIM.resolve(code)
    res = HC.resolve(m, s)
    cond = HC.deice_condition(res)
    return {
        "code": code, "model": m.get("model"), "series": m.get("series"),
        "state": LIM.state(lim, has_map=True),
        "heishamon": [{"bytes": h.get("top92_bytes"), "label": h.get("top92_label"), "kw": h.get("kw")}
                      for h in hm if h.get("outdoor_code") == code or h.get("same_as") == code],
        "aliases": HC.aliases().get(code, []),
        "map": {"version": mp["map_version"], "file": os.path.basename(mp["path"]),
                "url": RAW.format(sha=sha, path=mp["path"]), "size": mp["size"], "sha256": mp["sha256"]},
        "frequency": {"grid": list(s.get("frequency_grid_outdoor_c") or []),
                      "model_rows": _rows(lim["rows"], LIMIT_KEYS + ("origin",)),
                      "series_rows": _rows(s.get("frequency_limits"), LIMIT_KEYS),
                      "max_steps": _rows(lim["max_steps"], STEP_KEYS + ("origin",)),
                      "max_monotonic": HC.max_monotonic(HC.value(res.get("refrigerant")))},
        "operating_range": _plain(res.get("operating_range") or {}),
        "standby": _standby(m),
        "pump": _pump(m),
        "backup_heater_kw": _heater_kw(res),
        "deice": cond if cond.get("pipe_line_c") else None,
        "refrigerant": {"name": HC.value(res.get("refrigerant")),
                        "tsat": _tsat_poly(HC.value(res.get("refrigerant")))},
        "oem_validated": bool((val.get(code) or {}).get("oem_validated")),
        "user_validated": bool((val.get(code) or {}).get("user_validated")),
    }


def build(maps_dir: str, sha: str) -> dict:
    HC = core.load_module("hardware_config")
    cfg = core.load_module("config")
    models, series = HC.load_models(), HC.load_series()
    hm = [h for h in cfg.load(os.path.join(HC.DIR, "heishamon_models.yaml")).get("models") or [] if isinstance(h, dict)]
    val = cfg.load(VALIDATION) or {}
    with open(os.path.join(maps_dir, "index.json"), encoding="utf-8") as f:     # the maps index (publish_maps.py)
        src = json.load(f)
    out = []
    for mp in src["maps"]:
        code = mp["code"]
        m = models[code]
        e = entry(code, m, series[m["series"]], hm, mp, sha, val)
        if not has_frequency_limits(code):
            raise SystemExit(f"{code}: no frequency_max_steps and max_hz at fewer than {MIN_MAX_POINTS} grid points; "
                             "a Model in the manifest is planned for, so its maximum frequency must be known")
        if not e["heishamon"] and not e["aliases"]:
            raise SystemExit(f"{code}: no HeishaMon entry is this Model (heishamon_models.yaml)")
        out.append(e)
    return {"format": 2, "source": f"branch maps @ {sha}", "maps": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--maps", required=True, help="a checkout of the maps branch")
    ap.add_argument("--commit", required=True, help="the maps branch commit the URLs are pinned to")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    doc = build(a.maps, a.commit)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"{a.out}: {len(doc['maps'])} Models")


if __name__ == "__main__":
    main()
