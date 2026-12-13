"""The Molinaroli et al. (2017) rolling-piston compressor (simple/molinaroli.py, --comp moli) and the exact-property
cycle (--props exact) are CI cross-checks behind flags: the default cycle is unchanged, and the compressor solve closes
the paper's five equations. CoolProp is replaced here by an ideal gas with a Clausius-Clapeyron saturation line (the
Tests job has no CoolProp; the build job installs it)."""
import math, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)

# ---- an ideal-gas stand-in for CoolProp.CoolProp (not real properties: only the solver is tested)
cp_mod = types.ModuleType("CoolProp.CoolProp")
cp_mod.PT_INPUTS, cp_mod.HmassP_INPUTS, cp_mod.QT_INPUTS = 1, 2, 3
_R, _CP, _T0, _P0, _L, _HV0, _HL0, _CL = 8.314 / 0.052, 900.0, 273.15, 813e3, 315e3, 515e3, 200e3, 1800.0


class _AS:
    def __init__(self, backend, name):
        self.q = None

    def T_critical(self):
        return 351.0

    def update(self, k, a, b):
        if k == 1:
            self._p, self.t, self.q = a, b, None
        elif k == 2:
            self._p, self.t, self.q = b, _T0 + (a - _HV0) / _CP, None
        else:
            self.q, self.t = a, b
            self._p = _P0 * math.exp(-_L / _R * (1 / b - 1 / _T0))

    def p(self):
        return self._p

    def hmass(self):
        return _HL0 + _CL * (self.t - _T0) if self.q == 0 else _HV0 + _CP * (self.t - _T0)

    def smass(self):
        return 1800 + _CP * math.log(self.t / _T0) - _R * math.log(self._p / _P0)

    def rhomass(self):
        return self._p / (_R * self.t)

    def cpmass(self):
        return _CP

    def cvmass(self):
        return _CP - _R

    def T(self):
        return self.t


cp_mod.AbstractState = _AS
pkg = types.ModuleType("CoolProp"); pkg.CoolProp = cp_mod; pkg.__version__ = "stub"
sys.modules["CoolProp"], sys.modules["CoolProp.CoolProp"] = pkg, cp_mod

from tools.modelbuild.simple import model as M, cycle as C, molinaroli as MO

M.apply_series("J")
par = {"cv": 0.03, "e0": 0.7, "e1": 0.2, "hzs": 1.0, "sh": 5.0}
base = M.cycle(par, -5.0, 40.0, 50.0)
assert "comp" not in M.OPT and "props" not in M.OPT and base == M.cycle(par, -5.0, 40.0, 50.0, None, -10.0)

# ---- the five equations close at the solution; the discharge valve sets the over-compression
P = MO.props("R32")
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
        assert o["p4"] / pc > 1.1                      # a narrow one: the internal pressure above the discharge
# the scaled parameters: compressor B by displacement (24 / 16.11 cm3 for the J)
c = MO.scaled({}, C.V)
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

# ---- --props exact: CoolProp states (here the stand-in) in place of the shortcuts
M.OPT["props"] = "exact"
qe, pe_ = M.cycle(par, -5.0, 40.0, 50.0)
assert qe > 0 and pe_ > 0 and (qe, pe_) != base
M.OPT.pop("props")
print("ok")
