"""Fit the fitted model (ADR-0013) on the hardware files' certified and tested points (data.py) with the very formula
the integration runs (models/fitted_unit.py), and write its fitted_model.json. Needs SciPy (the integration does not).

    python -m tools.modelbuild.fitted.fit --version 2026.12.27-4     fit and write
    python -m tools.modelbuild.fitted.fit --held-out                 each Series predicted by a fit without it
    python -m tools.modelbuild.fitted.fit --score                    how close the shipped parameters are"""
from __future__ import annotations

import argparse
import concurrent.futures
import functools
import json
import os

import numpy as np

from .. import aux_loads as AUX, core
from . import data

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
OUT = os.path.join(REPO, "custom_components", "wp_optimizer", "models", "fitted_model.json")
FU = core.load_module("models.fitted_unit")
CAT = core.load_module("models.catalogue")
FL = core.load_module("models.frequency_limits")
NAMES = tuple(data.config()["parameters"])
EXPECTED, LOWEST, HIGHEST, SPREAD = np.array([data.config()["parameters"][n] for n in NAMES], float).T


def pump_kw(points: dict) -> np.ndarray:
    """The pump's share of the published electricity (EN 14511-3)."""
    u = data.units()
    return np.array([AUX.internal_pump_kw(f, u[c]["rf"], u[c]["dp"])
                     for c, f in zip(points["code"], points["flow_lpm"])])


def _model(theta) -> dict:
    return {"theta": dict(zip(NAMES, map(float, theta))), "units": data.units(), "fixed": data.config()["fixed"]}


def predict(theta, points: dict) -> tuple[np.ndarray, np.ndarray]:
    """(electricity kW without the pump, Hz) at the points."""
    model = _model(theta)
    power, hz = np.empty(len(points["code"])), np.empty(len(points["code"]))
    for code in np.unique(points["code"]):
        i = points["code"] == code
        power[i], hz[i] = FU.FittedUnit({"code": str(code)}, model=model).solve(
            *(points[k][i] for k in ("heat_kw", "outdoor_c", "return_c", "humidity_pct", "flow_lpm")))
    return power, hz


@functools.cache
def _kinds() -> list:
    """(catalogue entry, lowest, highest Hz), once per kind of heat pump: where the COP rules are checked."""
    kinds = {}
    for entry in CAT.models():
        if entry["code"] in data.units():
            low, high = FL.of_entry(entry).range
            kinds.setdefault((json.dumps(data.units()[entry["code"]]), low, high), entry)
    return [(entry, low, high) for (_, low, high), entry in kinds.items()]


def _log_cop(model: dict, entry: dict, rule: dict, hz) -> tuple[np.ndarray, np.ndarray]:
    """(ln of the COP without the pump, Hz) over the rule's outdoor x water temperatures x these frequencies."""
    air, outlet, hz = np.meshgrid(rule["outdoor_c"], rule["outlet_c"], hz, indexing="ij")
    unit = FU.FittedUnit(entry, model=model)
    power, heat = unit.solve_hz(hz, air, outlet, rule["humidity_pct"], unit.lpm)
    return np.log(heat / power), hz


def cop_slopes(theta) -> np.ndarray:
    """How the COP (without the pump) goes with the frequency, both in logarithms: must be below 0."""
    model, rule, out = _model(theta), data.config()["cop_falls_with_hz"], []
    for entry, low, high in _kinds():
        cop, hz = _log_cop(model, entry, rule, np.unique(np.clip(low + np.array(rule["above_min_hz"], float), low, high)))
        out.append((np.diff(cop, axis=2) / np.diff(np.log(hz), axis=2)).ravel())
    return np.concatenate(out)


def cop_rises(theta) -> np.ndarray:
    """How the COP (without the pump, in logarithms) goes with the outdoor temperature, per K: must be above 0."""
    model, rule, out = _model(theta), data.config()["cop_rises_with_air"], []
    for entry, _low, high in _kinds():
        cop, _hz = _log_cop(model, entry, rule, high * np.array(rule["hz_share"], float))
        out.append((np.diff(cop, axis=0) / np.diff(rule["outdoor_c"])[:, None, None]).ravel())
    return np.concatenate(out)


def errors(theta, points: dict, pump) -> np.ndarray:
    """What the fit makes small: the electricity against the points, the Hz past a known limit, a COP that does not
    fall with the frequency or rise with the air, the parameters away from what is expected."""
    c, (power, hz) = data.config(), predict(theta, points)
    root = np.sqrt(points["weight"])
    off = np.log((power + pump) / points["elec_kw"]) / c["points"]["electricity_sd"]
    k = c["points"]["outlier_from"]
    off = np.sign(off) * k * np.sqrt(2 * (np.sqrt(1 + (off / k) ** 2) - 1))      # squared: the soft L1
    past = np.maximum(np.log(hz / points["high_hz"]), 0) + np.maximum(
        np.log(np.maximum(points["low_hz"], 1e-3) / hz), 0)
    rule = c["cop_falls_with_hz"]
    rises = np.maximum(cop_slopes(theta) + rule["margin"], 0) / rule["sd"]
    air = c["cop_rises_with_air"]
    falls = np.maximum(air["margin"] - cop_rises(theta), 0) / air["sd"]
    return np.concatenate((root * off, root * past / c["limits"]["sd"], rises, falls, (theta - EXPECTED) / SPREAD))


def slopes(theta, points: dict, pump) -> np.ndarray:
    """How errors() changes with each parameter, over a hundredth of its spread."""
    here, out = errors(theta, points, pump), []
    for i, step in enumerate(SPREAD / 100):
        step = -step if theta[i] + step > HIGHEST[i] else step
        moved = theta.copy()
        moved[i] += step
        out.append((errors(moved, points, pump) - here) / step)
    return np.array(out).T


def fit(points: dict) -> np.ndarray:
    from scipy.optimize import least_squares
    found = least_squares(errors, EXPECTED, slopes, bounds=(LOWEST, HIGHEST), x_scale=SPREAD, xtol=1e-4, ftol=1e-5,
                          max_nfev=60, args=(points, pump_kw(points)))
    if not found.success:
        raise SystemExit(f"the fit did not settle: {found.message}")
    return found.x


def subset(points: dict, mask) -> dict:
    return {k: v[mask] for k, v in points.items()}


def score(theta, points: dict) -> np.ndarray:
    """The electricity's error per point, as a share."""
    return (predict(theta, points)[0] + pump_kw(points)) / points["elec_kw"] - 1


def report(theta, points: dict, title: str, off=None) -> None:
    off = score(theta, points) if off is None else off
    power, hz = (None, None) if theta is None else predict(theta, points)
    print(f"{title}: {len(off)} points, electricity off by {100 * abs(off).mean():.1f} % on average "
          f"(bias {100 * off.mean():+.1f} %)")
    if hz is not None:
        for name, known, past in (("lowest", points["low_hz"] > 0, hz < 0.95 * points["low_hz"]),
                                  ("highest", np.isfinite(points["high_hz"]), hz > 1.05 * points["high_hz"])):
            print(f"  Hz more than 5 % past the {name} known: {past[known].sum()} of {known.sum()} points")


def _without(series: str) -> tuple[str, np.ndarray, np.ndarray]:
    points = data.points()
    mine = np.array([data.models()[c]["series"] == series for c in points["code"]])
    return series, mine, score(fit(subset(points, ~mine)), subset(points, mine))


def held_out() -> None:
    points = data.points()
    off = np.empty(len(points["code"]))
    names = sorted({m["series"] for m in data.models().values()})
    with concurrent.futures.ProcessPoolExecutor(min(6, os.cpu_count() or 1)) as pool:
        for series, mine, found in pool.map(_without, names):
            off[mine] = found
            if mine.any():
                print(f"  {series}: {mine.sum()} points, {100 * abs(found).mean():.1f} % ({100 * found.mean():+.1f} %)")
    report(None, points, "Series the fit did not see", off)


def write(theta, version: str) -> None:
    lines = [f' {json.dumps(k)}: {json.dumps(v)}' for k, v in sorted(data.units().items())]
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(f'{{"version": {json.dumps(version)},\n"theta": {{\n' + ",\n".join(
            f' {json.dumps(n)}: {round(float(x), 6)}' for n, x in zip(NAMES, theta))
            + '\n},\n"fixed": {\n' + ",\n".join(f' {json.dumps(k)}: {json.dumps(v)}' for k, v in data.config()["fixed"].items())
            + '\n},\n"units": {\n' + ",\n".join(lines) + "\n}}\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version")
    ap.add_argument("--held-out", action="store_true")
    ap.add_argument("--score", action="store_true")
    a = ap.parse_args()
    if a.held_out:
        return held_out()
    points = data.points()
    theta = np.array([FU._MODEL["theta"][n] for n in NAMES]) if a.score else fit(points)
    for n, x, low, high in zip(NAMES, theta, LOWEST, HIGHEST):
        print(f"  {n:10s} {x:8.4f}{'  at its bound' if min(x - low, high - x) < 1e-3 else ''}")
    report(theta, points, "Fitted points")
    report(theta, data.points(("panasonic",)), "Panasonic's tables (not fitted)")
    if a.version:
        write(theta, a.version)


if __name__ == "__main__":
    main()
