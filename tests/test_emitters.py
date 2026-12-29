"""The emitter law (9 Dec): one Water loop model fit (fit_water_loop: capacity, U and n together); U used only
within a logical range for the house and certain to ±10 % (else the House model takes the measured house heat: the
bootstrap); heating hours without a flow reading are gaps; n only when certain (± ≤ 0.1, 1.0-1.4), else the emitter
type's default, with U and the capacity fitted again at it."""
import importlib, math, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
M = importlib.import_module("wpo.models.house_model")
F = importlib.import_module("wpo.models.fit"); WL = importlib.import_module("wpo.models.water_loop_fit")

p = M.Params(heat_loss=0.22, emitter_u=0.137, emitter_n=1.3)
rnd = random.Random(3)
def hours(u, n, noise=0.02, k=60):
    out = []
    for h in range(k):
        x = 6.0 + 10.0 * rnd.random()
        q = u * x ** n * math.exp(rnd.gauss(0, noise))
        out.append({"ts": 1.7e9 + h * 3600, "q": q, "room": 21.0, "flow": 21.0 + x, "inlet": 21.0 + x})
    return out

# 1. the logical range: Q_design = heat loss × 30 K at 2-40 K mean water excess; without a house model EN 442 2-60 kW at 50 K
lo, hi, what = WL.emitter_range(p, 1.3, True)
q = 0.22 * 30.0
assert abs(lo - q / 40 ** 1.3) < 1e-9 and abs(hi - q / 2 ** 1.3) < 1e-9 and "Q_design" in what
lo2, hi2, what2 = WL.emitter_range(p, 1.3, False)
assert abs(lo2 * 50 ** 1.3 - 2.0) < 1e-9 and abs(hi2 * 50 ** 1.3 - 60.0) < 1e-9 and "EN 442" in what2
# a large underfloor heating (#64: Q_design 3.6 kW, U 0.847 at n 1.2) is within the range
from types import SimpleNamespace as _NS
_lo, _hi, _ = WL.emitter_range(_NS(heat_loss=0.12), 1.2, True)
assert _lo < 0.847 < _hi, (_lo, _hi)

# 2. the one Water loop fit on 5-minute rows from a known water node (capacity 0.2, U 0.16 at n 1.3)
truth = M.Params(water_mass=0.2, emitter_u=0.16, emitter_n=1.3)
def series(days=3, noise=0.0, seed=1):
    g, out, x = random.Random(seed), [], 12.0
    for k in range(12 * 24 * days):
        q = 3.0 if (k // 12) % 3 != 2 else 0.0
        x2, _ = M.water_step(truth, x, q, 1 / 12)
        w = 20.5 + 0.5 * (x + x2) + g.gauss(0, noise)
        dt = q / (14.0 * 4.186 / 60)
        out.append({"ts": 1.79e9 + k * 300, "room": 20.5, "q": q, "flow": w + dt / 2, "inlet": w - dt / 2,
                    "flow_min": w + dt / 2 - 0.1, "dhw": 0.0, "lpm": 14.0})
        x = x2
    return out
start = M.Params(water_mass=0.1, emitter_u=0.11, emitter_n=1.3, heat_loss=0.22,
                 loop_dt=[[0.0, 0.0], [3.0, 3.0 / (14 * 4.186 / 60)], [6.0, 6.0 / (14 * 4.186 / 60)]])
rows5 = series()
wl = WL.fit_water_loop(rows5, start, 1.2, True, False)                       # accepted: EN 442 range, certain
assert wl["emitter_u_ok"] and wl["emitter_u"] is not None and wl["emitter_u_rel_sd"] < 0.10, wl
assert abs(wl["water_mass"] - 0.2) < 0.05 and wl["emitter_n"] in (1.2, 1.3, 1.4), wl
assert "EN 442" in wl["range_from"], wl
# a best n at the range's edge (fancoils, n 1.0, at the lower edge) fails the gate: the start value, U refitted at it
truth_f = truth
truth = M.Params(water_mass=0.2, emitter_u=0.16 * 12 ** 0.3, emitter_n=1.0)
we = WL.fit_water_loop(series(), start, 1.2, True, False)
truth = truth_f
assert we["emitter_n_at_edge"] and not we["emitter_n_ok"] and we["emitter_n"] == 1.2 and "edge" in we["n_from"], we
# n not fitted (water not corrected): the type's default, U and the capacity fitted at it
w0 = WL.fit_water_loop(rows5, start, 1.2, False, False)
assert w0["emitter_n"] == 1.2 and not w0["n_scores"] and not w0["emitter_n_ok"] and "not fitted" in w0["n_from"], w0
assert w0["emitter_u_fitted"] != wl["emitter_u_fitted"], (w0, wl)
# rejected: outside the range (emitters far too big for this house: Q_design 0.3 kW) → not used, the reason given
small = M.Params(**{**start.as_dict(), "heat_loss": 0.01})
wr = WL.fit_water_loop(rows5, small, 1.3, False, True)
assert wr["emitter_u"] is None and not wr["emitter_u_ok"] and "outside" in wr["why"], wr
assert wr["water_mass"] is not None                                          # the capacity is still usable
# rejected: too uncertain (> 10 %): noisy water readings over a short window
wn = WL.fit_water_loop(series(days=1, noise=3.0, seed=4), start, 1.3, False, False)
assert wn["emitter_u"] is None and ("uncertain" in wn["why"] or "too little" in wn["why"]), wn
# too little heating
assert WL.fit_water_loop(rows5[:100], start, 1.3, False, False)["water_mass"] is None
assert not hasattr(F, "fit_water_mass") and not hasattr(F, "_fit_emitters")   # the one fit only
print("water loop fit: range, uncertainty and the n gate ok")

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
SS = importlib.import_module("wpo.plan.state_space")
assert "water_step(" in inspect.getsource(F.room_heat_series) and "water_mass(p)" in inspect.getsource(SS.StateSpace)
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
fr = F.fit_all(rows, M.Params(**p.as_dict()), emitters_ok=False)
assert fr.ok and "emitter_u" not in fr.params, fr.params          # U and n only from the Water loop model
print("room heat: gaps and the bootstrap ok")

# 4. the fitted n's uncertainty: leave one day out (jackknife over the days' errors at each n's fit); a best n at the
#    grid's edge always fails the gate
def days_at(best, spread, k=6):
    g = random.Random(7)
    out = {}
    for n in WL.EMITTER_N_GRID:
        out[n] = {}
        for d in range(k):
            b = best + g.gauss(0, spread)
            out[n][d] = [(0.25 + (n - b) ** 2) * 100, 100]
    return out
sd, edge = WL.emitter_n_spread(days_at(1.3, 0.02))
assert sd is not None and sd < 0.1 and not edge, sd
sd2, _ = WL.emitter_n_spread(days_at(1.3, 0.4))
assert sd2 > 0.1, sd2                                      # the days disagree: uncertain
sd3, edge3 = WL.emitter_n_spread(days_at(1.7, 0.01))
assert edge3, (sd3, edge3)                                  # best beyond the range: at the edge
assert WL.emitter_n_spread({1.0: {0: [1, 1]}, 1.1: {0: [1, 1]}, 1.2: {0: [1, 1]}})[0] is None   # one day: not determinable
assert abs(WL._best_n({1.1: 1.0, 1.2: 0.5, 1.3: 1.0}) - 1.2) < 1e-9
assert not hasattr(F, "EMITTER_TYPE_N") and WL.EMITTER_N_START == 1.2
assert max(WL.EMITTER_N_GRID) == 1.6 and min(WL.EMITTER_N_GRID) == 1.0

# 5. the coordinator's choice of n
hass, c = T.setup(T.fc)
assert "emitter_type" not in c.settings                       # the type is fitted, not asked (the override: removed)
c.settings["correct_water_temps"] = True
c.watercal.days = [(0.0, 1.0, 10)]
c.local_fit.water_loop = None
assert c.local_fit.emitter_n_choice()[:2] == (1.2, True)                  # the neutral start until fitted
c.local_fit.water_loop = {"emitter_n_fitted": 1.3, "emitter_n_ok": True}
assert c.local_fit.emitter_n_choice()[:2] == (1.3, True)                  # then the last certain fit
c.local_fit.water_loop = {"emitter_n_fitted": 1.0, "emitter_n_ok": False}
assert c.local_fit.emitter_n_choice()[:2] == (1.2, True)
c.settings["correct_water_temps"] = False
n, fit_n, why = c.local_fit.emitter_n_choice()
assert n == 1.2 and not fit_n and "not corrected" in why, why
# a heat meter's own temperatures are right too (#103): fitted on them, once nearly all the rows are the meter's
met = [{"meter": True}] * 95 + [{}] * 5
assert c.local_fit.emitter_n_choice(met)[1] is False             # the box unticked: rows alone say nothing
c.meter_on = True
assert c.local_fit.emitter_n_choice(met)[:2] == (1.2, True)
assert c.local_fit.emitter_n_choice(met[:50] + [{}] * 50)[1] is False    # half of them HeishaMon's, uncorrected
assert c.local_fit.emitter_n_choice([])[1] is False and c.local_fit.emitter_n_choice()[1] is False
c.meter_on = False
print("emitter exponent choice ok")

# the fit message gives the emitter law once, as the plan uses it: fitted together with the house, that part has it
M_ = importlib.import_module("wpo.history.fit_run").emitter_message
law = {"emitter_u": 0.145, "emitter_n": 1.2, "n_from": "1.2 until fitted; fitted n 1.6 not used: at the range's edge"}
assert M_(law, True, "; else the start value") == ""
assert M_(law, False, "").startswith("; emitters U 0.145 at n 1.2 (")
assert "not used (too little heating (3 h))" in M_({"emitter_u": None, "why": "too little heating (3 h)"}, False, "")
