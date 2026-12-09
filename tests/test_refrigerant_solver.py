"""The cycle solver: the default (10 relaxation steps) is unchanged; the Newton option (model build) solves the
condenser's plate-area balance and the coil's balance, and stays close to the default below 50 Hz."""
import importlib, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # stand-in HA, the package as "wpo"
RF = importlib.import_module("wpo.refrigerant")

p = RF.defaults()
rnd = random.Random(1)
pts = [(rnd.uniform(15, 90), rnd.uniform(22, 45), rnd.uniform(10, 25), rnd.uniform(-12, 15)) for _ in range(60)]
assert not p.get("_newton")                           # the integration keeps the relaxation steps by default
legacy = [RF.heating(p, *x) for x in pts]
pn = {**p, "_newton": True}                           # the solver is chosen per parameter set (no module state)
for (hz, tr, lpm, ta), a in zip(pts, legacy):
    o = RF.heating(pn, hz, tr, lpm, ta)
    _, area, te_coil, _ = RF._heat_eval(pn, hz, tr, lpm, ta, None, RF.fan_of(hz, ta), 0.0, max(0.5, lpm) * RF.CW,
                                        o.t_cond, o.t_evap, o.m, need_form=True)
    assert abs(area) < 1e-3 and abs(te_coil - o.t_evap) < 1e-2, (hz, tr, lpm, ta, area, te_coil - o.t_evap)
    if hz < 50:
        assert abs(a.heat_kw - o.heat_kw) / o.heat_kw < 0.01, (hz, a.heat_kw, o.heat_kw)

# solves in parallel threads (the series model and the refrigerant fit run in HA's executor) give the same results
import concurrent.futures as _cf
def _both(x):
    return RF.heating(pn, *x).heat_kw, RF.heating(p, *x).heat_kw
with _cf.ThreadPoolExecutor(8) as ex:
    par = list(ex.map(_both, pts * 4))
ser = [_both(x) for x in pts * 4]
assert all(abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9 for a, b in zip(par, ser))
print("cycle solver ok (Newton solves the balances; default unchanged)")
