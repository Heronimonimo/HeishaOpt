"""Write what the integration needs of the fitted model (ADR-0013) from heatpump_cycle_model.py, the model as it was
fitted: custom_components/wp_optimizer/models/fitted_model.json and refrigerants.npz, and the reference points of
tests/test_fitted_unit.py. Needs SciPy (the integration does not).

    python -m tools.modelbuild.fitted.build 2026.12.27-1"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

from tools.modelbuild.fitted import heatpump_cycle_model as H

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
OUT = os.path.join(REPO, "custom_components", "wp_optimizer", "models")
REFERENCE = os.path.join(REPO, "tests", "data", "fitted_reference.json")
UNIT_KEYS = ("ref", "disp", "rf", "dp", "air", "sc", "vi")      # its limits come from the manifest


def model(version: str) -> dict:
    units = {k.removeprefix("WH-"): {x: v[x] for x in UNIT_KEYS} for k, v in sorted(H.MODEL["units"].items())}
    return {"version": version, "theta": H.MODEL["theta"], "units": units}


def refrigerants() -> dict:
    """Per refrigerant, by evaporating (1 K from -50 °C) and condensing temperature (1 K from 10 °C to its highest)."""
    out, evap = {}, np.arange(-50.0, 31.0)
    for name in H.FLUIDS:
        f = H.fluid(name)
        top = f.tc_max
        cond = np.minimum(np.append(np.arange(10.0, np.floor(top) + 1), np.ceil(top)), top)
        out |= {f"{name}_top": np.array(top), f"{name}_h1": f.h1(evap), f"{name}_rho": f.rho1(evap),
                f"{name}_h3": f.h3(cond), f"{name}_wi": np.maximum(f.wis(evap, cond), 2.0).astype(np.float32),
                f"{name}_pr": np.exp(f.lpc(cond)[None] - f.lpe(evap)[:, None]).astype(np.float32)}
    return out


def reference(per_unit: int = 12) -> dict:
    """Random points of every Model with the fitted model's own answers (the electricity without the pump)."""
    rng, rows = np.random.default_rng(1), []
    for name, u in sorted(H.MODEL["units"].items()):
        q, air = u["air"] / 6 * rng.uniform(0.25, 1.2, per_unit), rng.uniform(-15, 15, per_unit)
        rh, ret = rng.uniform(50, 100, per_unit), rng.uniform(22, 48, per_unit)
        lpm = u["rf"] * rng.uniform(0.6, 1.2, per_unit)
        r = H.predict(name, q, air, rh, ret, lpm)
        power = r["elec_kw"] - H.pump_kw(lpm, u["rf"], u["dp"])
        rows += [[name.removeprefix("WH-"), *(round(float(x), 5) for x in row)]
                 for row in zip(q, air, rh, ret, lpm, power, r["hz_model"])]
    return {"columns": ["code", "heat_kw", "outdoor_c", "humidity_pct", "return_c", "flow_lpm", "electricity_kw", "hz"],
            "rows": rows}


def _dump(doc: dict, path: str, *lists: str) -> None:
    """JSON with one line per entry of these parts."""
    body = {k: "\n".join(["[" if isinstance(v, list) else "{", ",\n".join(
        " " + (json.dumps(x) if isinstance(v, list) else f"{json.dumps(x)}: {json.dumps(v[x])}") for x in v),
        "]" if isinstance(v, list) else "}"]) if k in lists else json.dumps(v) for k, v in doc.items()}
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("{" + ",\n".join(f"{json.dumps(k)}: {v}" for k, v in body.items()) + "}\n")


def main(version: str) -> None:
    _dump(model(version), os.path.join(OUT, "fitted_model.json"), "theta", "units")
    np.savez_compressed(os.path.join(OUT, "refrigerants.npz"), **refrigerants())
    os.makedirs(os.path.dirname(REFERENCE), exist_ok=True)
    _dump(reference(), REFERENCE, "rows")


if __name__ == "__main__":
    main(sys.argv[1])
