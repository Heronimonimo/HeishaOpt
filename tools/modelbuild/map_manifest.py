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
  tank_max_c               the hottest tank the heat pump heats to by itself (service manual); null: not known
  refrigerant              its name and saturation temperature polynomial (the water-sensor check's physics bound)
  oem_validated, user_validated   labels only (true / false): validated on OEM data / on users' own units; the
                           evidence stays in config/map_validation.yaml; they gate nothing

Read from the maps branch's index.json (the maps index, publish_maps.py) and the hardware files.

Everything but `map` comes from the hardware files (hardware_part), so a change there reaches the manifest without the
maps branch: --refresh rewrites those fields in place for the Models already listed (all, or the codes given), keeps
each `map` block and the source line, and rewrites docs/supported-models.md (support_table). Only the maps workflow adds
or removes a Model. tests/test_supported_models.py fails when an entry differs from a fresh build (stale).

Usage: python -m tools.modelbuild.map_manifest --maps <maps branch checkout> --commit <sha> [--out <path>]
       python -m tools.modelbuild.map_manifest --refresh [CODE ...]"""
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


def _sources() -> dict:
    """The hardware files every entry is built from: Models, Series, HeishaMon names, the validation labels."""
    HC, cfg = core.load_module("hardware_config"), core.load_module("config")
    hm = [h for h in cfg.load(os.path.join(HC.DIR, "heishamon_models.yaml")).get("models") or [] if isinstance(h, dict)]
    return {"models": HC.load_models(), "series": HC.load_series(), "hm": hm, "val": cfg.load(VALIDATION) or {}}


def hardware_part(code: str, src: dict | None = None) -> dict:
    """A Model's manifest entry without `map`: everything the hardware files give (limits, HeishaMon names, ranges, ...),
    checked as the manifest needs it (a planned-for Model has its maximum frequency and a HeishaMon name)."""
    from . import aux_loads as AUX, limits as LIM
    src = src or _sources()
    HC = core.load_module("hardware_config")
    m = src["models"][code]
    lim = LIM.resolve(code)
    res = HC.resolve(m, src["series"][m["series"]])
    cond = HC.deice_condition(res)
    val = src["val"]
    e = {
        "code": code, "model": m.get("model"), "series": m.get("series"),
        "state": LIM.state(lim, has_map=True),
        "heishamon": [{"bytes": h.get("top92_bytes"), "label": h.get("top92_label"), "kw": h.get("kw")}
                      for h in src["hm"] if h.get("outdoor_code") == code or h.get("same_as") == code],
        "aliases": HC.aliases().get(code, []),
        "frequency": {"grid": list(src["series"][m["series"]].get("frequency_grid_outdoor_c") or []),
                      "model_rows": _rows(lim["rows"], LIMIT_KEYS + ("origin",)),
                      "series_rows": _rows(src["series"][m["series"]].get("frequency_limits"), LIMIT_KEYS),
                      "max_steps": _rows(lim["max_steps"], STEP_KEYS + ("origin",)),
                      "max_monotonic": HC.max_monotonic(HC.value(res.get("refrigerant")))},
        "operating_range": _plain(res.get("operating_range") or {}),
        "current_limit_kw": AUX.current_limit(m)[0],
        "aux_loads": {k: v for k, v in AUX.header(code).items() if k in ("electronics_kw", "unit_heaters")},
        "standby": _standby(m),
        "pump": _pump(m),
        "backup_heater_kw": _heater_kw(res),
        "deice": cond if cond.get("pipe_line_c") else None,
        "tank_max_c": HC.value(res.get("tank_max_c")),
        "refrigerant": {"name": HC.value(res.get("refrigerant")),
                        "tsat": _tsat_poly(HC.value(res.get("refrigerant")))},
        "oem_validated": bool((val.get(code) or {}).get("oem_validated")),
        "user_validated": bool((val.get(code) or {}).get("user_validated")),
    }
    if not has_frequency_limits(code):
        raise SystemExit(f"{code}: no frequency_max_steps and max_hz at fewer than {MIN_MAX_POINTS} grid points; "
                         "a Model in the manifest is planned for, so its maximum frequency must be known")
    if not e["heishamon"] and not e["aliases"]:
        raise SystemExit(f"{code}: no HeishaMon entry is this Model (heishamon_models.yaml)")
    return json.loads(json.dumps(e, ensure_ascii=False))     # as written: tuples as lists, the file's own types


def _with_map(hw: dict, mp_block: dict) -> dict:
    """The entry in the file's key order: `map` after `aliases`."""
    out = {}
    for k, v in hw.items():
        out[k] = v
        if k == "aliases":
            out["map"] = mp_block
    return out


def entry(code: str, mp: dict, sha: str, src: dict | None = None) -> dict:
    return _with_map(hardware_part(code, src), {
        "version": mp["map_version"], "file": os.path.basename(mp["path"]),
        "url": RAW.format(sha=sha, path=mp["path"]), "size": mp["size"], "sha256": mp["sha256"]})


def build(maps_dir: str, sha: str) -> dict:
    src = _sources()
    with open(os.path.join(maps_dir, "index.json"), encoding="utf-8") as f:     # the maps index (publish_maps.py)
        index = json.load(f)
    return {"format": 2, "source": f"branch maps @ {sha}", "maps": [entry(mp["code"], mp, sha, src) for mp in index["maps"]]}


def _write(doc: dict, path: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
        f.write("\n")


def stale(path: str = OUT) -> dict[str, list[str]]:
    """Per Model in the manifest, the fields (not `map`) that differ from a fresh build from the hardware files."""
    src = _sources()
    out = {}
    for e in json.load(open(path, encoding="utf-8"))["maps"]:
        hw = hardware_part(e["code"], src)
        d = [k for k in hw if hw[k] != e.get(k)] + [k for k in e if k != "map" and k not in hw]
        if d:
            out[e["code"]] = d
    return out


def refresh(codes=None, path: str = OUT) -> dict[str, list[str]]:
    """Rewrite the hardware fields of the Models already in the manifest (all, or `codes`), keeping each `map` block and
    the source line; returns the changed fields per Model. A code not in the manifest is refused: the maps workflow
    adds and removes Models."""
    doc = json.load(open(path, encoding="utf-8"))
    have = [e["code"] for e in doc["maps"]]
    unknown = [c for c in codes or () if c not in have]
    if unknown:
        raise SystemExit(f"not in the manifest: {', '.join(unknown)} (a Model is added by the maps workflow, with its map)")
    src, changed = _sources(), {}
    for i, e in enumerate(doc["maps"]):
        if codes and e["code"] not in codes:
            continue
        new = _with_map(hardware_part(e["code"], src), e["map"])
        d = [k for k in new if new[k] != e.get(k)] + [k for k in e if k not in new]
        if d:
            changed[e["code"]] = d
            doc["maps"][i] = new
    if changed:
        _write(doc, path)
    return changed


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--maps", help="a checkout of the maps branch")
    ap.add_argument("--commit", help="the maps branch commit the URLs are pinned to")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--refresh", nargs="*", metavar="CODE",
                    help="rewrite the hardware fields of the listed Models (none given: all) in place, then the table")
    a = ap.parse_args(argv)
    if a.refresh is not None:
        if a.maps or a.commit:
            ap.error("--refresh takes no --maps / --commit: it keeps each Model's map")
        changed = refresh(a.refresh, a.out)
        for c, d in changed.items():
            print(f"{c}: {', '.join(d)}")
        print(f"{os.path.relpath(a.out)}: {len(changed)} Model(s) changed" if changed else f"{os.path.relpath(a.out)}: up to date")
        from . import support_table
        support_table.main(["--write"])
        return
    if not (a.maps and a.commit):
        ap.error("--maps and --commit are needed (or --refresh)")
    doc = build(a.maps, a.commit)
    _write(doc, a.out)
    print(f"{a.out}: {len(doc['maps'])} Models")


if __name__ == "__main__":
    main()
