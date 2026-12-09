"""The emitter law's inputs (9 Dec): the House model takes the emitters' output only once the emitter law is fitted
within a logical range for the house (else the measured house heat: the bootstrap); heating hours without a flow
reading are gaps; the exponent n from the Water loop model only when certain (± ≤ 0.1, 1.0-1.4), else the emitter
type's default."""
import importlib, math, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
M = importlib.import_module("wpo.model")
F = importlib.import_module("wpo.fit")

p = M.Params(heat_loss=0.22, emitter_u=0.137, emitter_n=1.3)
rnd = random.Random(3)
def hours(u, n, noise=0.02, k=60):
    out = []
    for h in range(k):
        x = 6.0 + 10.0 * rnd.random()
        q = u * x ** n * math.exp(rnd.gauss(0, noise))
        out.append({"ts": 1.7e9 + h * 3600, "q": q, "room": 21.0, "flow": 21.0 + x, "inlet": 21.0 + x})
    return out

# 1. the logical range: Q_design = heat loss × 30 K at 5-40 K mean water excess; without a house model EN 442 2-60 kW at 50 K
lo, hi, what = F.emitter_range(p, 1.3, True)
q = 0.22 * 30.0
assert abs(lo - q / 40 ** 1.3) < 1e-9 and abs(hi - q / 5 ** 1.3) < 1e-9 and "Q_design" in what
lo2, hi2, what2 = F.emitter_range(p, 1.3, False)
assert abs(lo2 * 50 ** 1.3 - 2.0) < 1e-9 and abs(hi2 * 50 ** 1.3 - 60.0) < 1e-9 and "EN 442" in what2

# 2. accepted: U set, the diagnostic in res.emitters
for prior in (None, p):
    res, pe = F.FitResult(), M.Params(**{**p.as_dict(), "emitter_u": 0.3})
    assert F._fit_emitters(hours(0.137, 1.3), pe, res, [], 1.3, prior)
    assert abs(pe.emitter_u - 0.137) / 0.137 < 0.03 and res.emitters["in_use"] and res.emitters["u_rel_sd"] < 0.01, res.emitters
# rejected: outside the range (emitters far too big for this house: a wrong heat or water reading) → U kept, the house fit gets the measured heat
res, pe = F.FitResult(), M.Params(**{**p.as_dict(), "emitter_u": 0.3})
assert not F._fit_emitters(hours(3.0, 1.3), pe, res, [], 1.3, p)
assert pe.emitter_u == 0.3 and not res.emitters["in_use"] and "outside" in res.emitters["why"], res.emitters
# rejected: too uncertain (> 10 %)
res = F.FitResult()
assert not F._fit_emitters(hours(0.137, 1.3, noise=1.5, k=50), M.Params(**p.as_dict()), res, [], 1.3, p)
assert "uncertain" in res.emitters["why"], res.emitters
print("emitter fit: range and uncertainty ok")

# 3. the room heat from the water node in every hour: a heating hour without a flow reading is a gap; without an
#    accepted emitter law the measured heat (the bootstrap); after a stop the cooling water keeps warming the room
rs = [{"ts": 3600.0 * k, "q": q, "room": 21.0, "flow": 21.0 + M.water_steady(p, 3.0) if k == 0 else 30.0}
      for k, q in enumerate((3.0, 3.0, 0.0, 0.0, 3.0))]
rh = F.room_heat_series(rs, p)
x, want = M.water_steady(p, 3.0), []
for r in rs:                                          # the plan's simulation: model.water_step, the same capacity
    x, e = M.water_step(p, x, r["q"], 1.0)
    want.append(e)
assert all(abs(rh[r["ts"]] - w) < 1e-9 for r, w in zip(rs, want)), (rh, want)
assert rh[7200.0] > 0.05 and M.water_mass(p) == M.WATER_MASS_DEFAULT > 0          # off: the water still gives heat
assert F.room_heat_series([dict(rs[0], flow=None)], p)[0.0] is None             # heating without flow: a gap
assert F.room_heat_series(rs, M.Params(**{**p.as_dict(), "emitter_u": 0.0}))[7200.0] == 0.0   # bootstrap: measured
# the 5-minute rows of an hour step the node per 5 minutes (the hour's mean)
five = [{"ts": 3600.0 + 300 * i, "q": 6.0 if i < 6 else 0.0} for i in range(12)]
rh5 = F.room_heat_series(rs[:2], p, five)
assert abs(rh5[3600.0] - rh[3600.0]) > 1e-3
# the plan and the house fit share the path: model.water_step with model.water_mass (no 'water follows at once')
import inspect
O = importlib.import_module("wpo.optimizer")
assert "water_step(" in inspect.getsource(F.room_heat_series) and "water_mass(p)" in inspect.getsource(O._optimise)
assert "C = water_mass(p)" in inspect.getsource(M.water_step)
# the house fit with rejected emitters runs on the measured heat and keeps the emitters' U
rows = []
t = 21.0
for h in range(24 * 20):
    out = 5.0 + 4 * math.sin(h / 24 * 2 * math.pi)
    qh = 2.0 + 0.5 * math.sin(h / 7)
    t += (qh - 0.2 * (t - out) + 0.6) / 20.0
    rows.append({"ts": 1.7e9 + h * 3600, "room": t, "out": out, "wind": 0.0, "irr": 0.0, "q": qh, "pel": 0.6, "dhw": 0.0,
                 "flow": None})
fr = F.fit_all(rows, M.Params(**p.as_dict()))
assert fr.emitters and not fr.emitters.get("in_use"), fr.emitters
print("room heat: gaps and the bootstrap ok")

# 4. the fitted n's uncertainty from the profile over n
sc = {1.0: 1.0, 1.1: 0.8, 1.2: 0.7, 1.3: 0.68, 1.4: 0.72}
sd = F.emitter_n_sd(sc, 100.0)
assert sd is not None and 0 < sd < 0.1, sd
assert F.emitter_n_sd(sc, 1.0) > 0.1                      # one hour: uncertain
assert F.emitter_n_sd({1.0: 0.9, 1.1: 0.8, 1.2: 0.7}, 100.0) is None    # best at the edge: not determinable
assert F.EMITTER_TYPE_N == {"radiators": 1.3, "underfloor": 1.1, "fancoil": 1.0, "mixed": 1.15}
assert max(F.EMITTER_N_GRID) == 1.4 and min(F.EMITTER_N_GRID) == 1.0

# 5. the coordinator's choice of n
hass, c = T.setup(T.fc)
c.settings["emitter_type"] = "mixed"
c.settings["correct_water_temps"] = True
c.watercal.days = [(0.0, 1.0, 10)]
c.hydraulic = {"emitter_n": 1.2, "emitter_n_sd": 0.05, "emitter_n_ok": True}
assert c.emitter_n_choice()[0] == 1.2
c.hydraulic = {"emitter_n": 1.2, "emitter_n_sd": 0.2, "emitter_n_ok": False}
n, why = c.emitter_n_choice()
assert n == 1.15 and "0.2" in why, why
c.settings["correct_water_temps"] = False
assert c.emitter_n_choice()[0] == 1.15
print("emitter exponent choice ok")
