"""The cycle solver: the default (10 relaxation steps) is unchanged; the Newton option (model build) solves the
condenser's plate-area balance and the coil's balance, and stays close to the default below 50 Hz."""
import importlib, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # stand-in HA, the package as "wpo"
RF = importlib.import_module("wpo.refrigerant")

p = RF.defaults()
rnd = random.Random(1)
pts = [(rnd.uniform(15, 90), rnd.uniform(22, 45), rnd.uniform(10, 25), rnd.uniform(-12, 15)) for _ in range(60)]
assert RF.SOLVER_NEWTON is False                      # the integration keeps the relaxation steps
legacy = [RF.heating(p, *x) for x in pts]
RF.SOLVER_NEWTON = True
try:
    for (hz, tr, lpm, ta), a in zip(pts, legacy):
        o = RF.heating(p, hz, tr, lpm, ta)
        RF._NEED = True
        try:
            _, area, te_coil, _ = RF._heat_eval(p, hz, tr, lpm, ta, None, RF.fan_of(hz, ta), 0.0, max(0.5, lpm) * RF.CW,
                                                o.t_cond, o.t_evap, o.m)
        finally:
            RF._NEED = False
        assert abs(area) < 1e-3 and abs(te_coil - o.t_evap) < 1e-2, (hz, tr, lpm, ta, area, te_coil - o.t_evap)
        if hz < 50:
            assert abs(a.heat_kw - o.heat_kw) / o.heat_kw < 0.01, (hz, a.heat_kw, o.heat_kw)
finally:
    RF.SOLVER_NEWTON = False
assert RF._NEED is False
print("cycle solver ok (Newton solves the balances; default unchanged)")
