"""The physical cycle model (tools/modelbuild/cycle_model/physical.py) and its parameter sets: energy balance, the right
directions, a map slab the same as its single points."""
import functools
import glob
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.modelbuild import build_maps as B                      # noqa: E402
from tools.modelbuild.cycle_model import physical as P            # noqa: E402

SETS = sorted(glob.glob(os.path.join(ROOT, "tools/modelbuild/studies/params/phys_*.json")))
assert SETS and all(P.is_physical(f) for f in SETS)
assert not P.is_physical(os.path.join(ROOT, "tools/modelbuild/rounds/R1/params/B2/H5.json"))
for fn in SETS:
    doc = P.load(fn)
    for code in doc["models"]:
        s = P.solve(doc, code, 40.0, np.array([-10., 0., 7., 15.]), 30.0, .85, 15.0)
        assert s["ok"].all() and (np.diff(s["q"]) > 0).all() and (np.diff(s["q"] / s["p"]) > 0).all(), (code, "outdoor", s)
        s = P.solve(doc, code, 40.0, 7.0, np.array([25., 35., 45.]), .85, 15.0)
        assert s["ok"].all() and (np.diff(s["q"] / s["p"]) < 0).all(), (code, "water", s)
        s = P.solve(doc, code, np.array([20., 40., 70.]), 7.0, 30.0, .85, 15.0)
        assert s["ok"].all() and (np.diff(s["q"]) > 0).all() and (np.diff(s["p"]) > 0).all(), (code, "Hz", s)
        assert (s["te"] < 7).all() and (s["tc"] > 30).all() and (s["q"] / s["p"] < 10).all(), (code, s)
        B._init(fn, 20, code)
        hzs, rets, solve = [20., 24., 28.], [15., 27., 39.], functools.partial(B.point, code)
        slab = B._slab((85, 12.0, 2.0), solve, rets, hzs, None)
        one = [v for r in rets for h in hzs for v in solve(h, 2.0, r, 85, 12.0)]
        assert np.allclose(slab, one, rtol=1e-3), (code, slab, one)
    print("physical model", os.path.basename(fn), "ok")
B._init(os.path.join(ROOT, "tools/modelbuild/rounds/R1/params/B2/H5.json"), 20, "MDC05H3E5")
assert B._PHYS is None and B.point("MDC05H3E5", 40.0, 7.0, 30.0, 85, 12.0)[0] > 3
# hot air with cold water: the condenser is hardly warmer than the outdoor coil; the electricity stays positive and smooth
for fn in SETS:
    doc = P.load(fn)
    for code in doc["models"]:
        air = np.arange(20., 34.)
        s = P.solve(doc, code, 30.0, air, 18.0, .7, 15.0)
        assert s["ok"].all() and (s["p"] > .05).all(), (code, "hot air", s["p"])
        bend = np.abs(s["p"][2:] - 2 * s["p"][1:-1] + s["p"][:-2]) / s["p"][1:-1]
        assert (bend < .05).all(), (code, "a kink", bend)
