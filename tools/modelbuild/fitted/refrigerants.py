"""Write the integration's refrigerants.npz for the fitted model (ADR-0013): per refrigerant, by evaporating (1 K from
evap_from_c) and condensing temperature (1 K from cond_from_c to its highest), the states of the cycle with the
superheat and subcooling of config/fitted.yaml. Every state comes from CoolProp's Helmholtz equation of state (owner,
13 Dec 2026), never from its bicubic or TTSE tables: their R290 states were wrong.

    python -m tools.modelbuild.fitted.refrigerants      needs CoolProp"""
from __future__ import annotations

import os

import numpy as np

from .. import core
from . import data

OUT = os.path.join(core.PKG_DIR, "models", "refrigerants.npz")
T0 = core.load_module("models.physics").T0_K
COOLPROP = {"R290": "n-Propane"}                       # where its name differs from ours


def table(name: str) -> dict:
    """{key: values} of one refrigerant (fitted_unit.py: _refrigerant)."""
    import CoolProp as CP
    c, r, state = data.config()["fixed"], data.config()["refrigerants"], CP.AbstractState("HEOS", COOLPROP.get(name, name))

    def at(inputs, a, b, *want):
        state.update(inputs, a, b)
        return [getattr(state, w)() for w in want]
    top = min(state.T_critical() - T0 - r["below_critical_k"], r["cond_to_c"])
    evap = np.arange(c["evap_from_c"], r["evap_to_c"] + 1)
    cond = np.minimum(np.append(np.arange(c["cond_from_c"], np.floor(top) + 1), np.ceil(top)), top)
    low, high = ([at(CP.QT_INPUTS, 1.0, t + T0, "p")[0] for t in x] for x in (evap, cond))
    gas = [at(CP.PT_INPUTS, p, t + c["superheat_k"] + T0, "rhomass", "hmass", "smass") for t, p in zip(evap, low)]
    work = [[(at(CP.PSmass_INPUTS, p, s, "hmass")[0] - h) / 1e3 if x > t else 0.0 for x, p in zip(cond, high)]
            for t, (_, h, s) in zip(evap, gas)]
    liquid = [at(CP.PT_INPUTS, p, x - c["subcooling_k"] + T0, "hmass")[0] / 1e3 for x, p in zip(cond, high)]
    return {"top": np.array(top), "h1": np.array([g[1] / 1e3 for g in gas]), "rho": np.array([g[0] for g in gas]),
            "h3": np.array(liquid), "wi": np.maximum(work, r["least_work_kj_per_kg"]).astype(np.float32),
            "pr": np.divide.outer(high, low).T.astype(np.float32)}


def main() -> None:
    names = sorted({u["ref"] for u in data.units().values()})
    np.savez_compressed(OUT, **{f"{n}_{k}": v for n in names for k, v in table(n).items()})


if __name__ == "__main__":
    main()
