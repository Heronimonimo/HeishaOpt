"""The Molinaroli et al. (2017) rolling-piston compressor (simple/molinaroli.py, --comp moli) is a CI cross-check
behind a flag: the default cycle is unchanged, and the compressor solve closes the paper's five equations (CoolProp's
equation of state; the Tests job installs CoolProp)."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
from tools.modelbuild.simple import model as M, cycle as C, molinaroli as MO

M.apply_series("J")
par = {"cv": 0.03, "e0": 0.7, "e1": 0.2, "hzs": 1.0, "sh": 5.0}
base = M.cycle(par, -5.0, 40.0, 50.0)
assert "comp" not in M.OPT and base == M.cycle(par, -5.0, 40.0, 50.0, None, -10.0)

# ---- the five equations close at the solution; the discharge valve sets the over-compression
P = MO.props("R32")
assert P.backend == "HEOS"
for mad in (86.1, 1.0):
    c = MO.scaled({"mad": mad}, C.V)
    pe, pc = P.psat(263.15), P.psat(333.15)
    o = MO.solve(P, c, pe, pc, 268.15, 60.0, 280.15)
    res = MO.residuals(P, c, pe, pc, 268.15, 60.0, 280.15, o)
    assert max(abs(v) for v in res) < 1e-4, res
    assert o["p4"] > pc and o["ml"] > 0 and o["p_el"] > 0
    if mad == 86.1:
        assert o["p4"] / pc < 1.01                     # a wide valve: next to no over-compression
    else:
        assert o["p4"] / pc > 1.05                     # a narrow one: the internal pressure above the discharge
c = MO.scaled({}, C.V)                                 # compressor B by displacement (24 / 16.11 cm3 for the J)
assert abs(c["ua_suc"] - 16.05 * 24 / 16.11) < 1e-9 and abs(c["a_dis"] - 86.1e-6 * 24 / 16.11) < 1e-15

# ---- through the Simple model's cycle with --comp moli, and back
M.OPT["comp"] = "moli"
q, p = M.cycle(par, -5.0, 40.0, 50.0, None, 2.0)
assert q > 0 and p > 0 and q / p > 1.5
names, unpack = M.make_unpack({"mat", "mal", "mwl", "mvic", "mad"}, {"_fixed": (), "cv": 0.03, "e0": 0.7, "e1": 0.0})
assert not {"cv", "e0", "e1"} & set(names) and {"mat", "mad"} <= set(names)
pp = unpack([0.45, 0.2, 500.0, -0.1, 3.0, 2.0, 1000.0])
assert pp["mat"] == 300.0 and pp["mal"] == 0.1 and pp["mwl"] == 3.0 and pp["mvic"] == 1.15 and pp["mad"] == 200.0, pp
M.OPT.pop("comp")
assert M.cycle(par, -5.0, 40.0, 50.0) == base
print("ok")
