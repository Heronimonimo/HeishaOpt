"""The heating water as the loop's mean (0.28): the outlet reads half the heat pump's ΔT above it while heating
(model.outlet_rise from Params.loop_dt), the water's mean from outlet and inlet (model.water_reading), the fits
on it, the plan's outlet, and the ΔT table from the pump (pumping.loop_dt_table)."""
import math, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
import importlib
M = importlib.import_module("wpo.model")
F = importlib.import_module("wpo.fit")
O = importlib.import_module("wpo.optimizer")
PC = importlib.import_module("wpo.pumpctl")
PM = importlib.import_module("wpo.pumping")

LPM = 12.3
TAB = [[q, PC.delta_t(q, LPM)] for q in PM.LOOP_DT_Q]
p = M.Params(heat_loss=0.22, thermal_mass=25.0, mass_coupling=2.7, internal_gain=1.0, emitter_u=0.137, emitter_n=1.4,
             qmin=2.3, qmin_out=0.08, water_mass=0.16, loop_dt=TAB)
p_old = M.Params(**{**p.as_dict(), "loop_dt": None})

# outlet_rise: half the ΔT at the pump flow, 0 without heat or without the table; between the points linear
dt3 = PC.delta_t(3.0, LPM)
assert abs(M.outlet_rise(p, 3.0) - dt3 / 2) < 1e-9 and 3.3 < dt3 < 3.7, dt3
assert abs(M.outlet_rise(p, 3.2) - PC.delta_t(3.2, LPM) / 2) < 1e-9           # ΔT is linear in q at one flow
assert abs(M.outlet_rise(p, 0.2) - PC.delta_t(0.2, LPM) / 2) < 1e-9           # below the table
assert abs(M.outlet_rise(p, 15.0) - PC.delta_t(15.0, LPM) / 2) < 1e-9         # beyond it: the last flow
assert M.outlet_rise(p, 0.0) == 0.0 and M.outlet_rise(p_old, 3.0) == 0.0

# water_reading: the mean of outlet and inlet; without the inlet the outlet less the rise; without the table the outlet
assert M.water_reading(p, 32.0, 28.0, 3.0) == 30.0
assert abs(M.water_reading(p, 32.0, None, 3.0) - (32.0 - dt3 / 2)) < 1e-9
assert M.water_reading(p_old, 32.0, 28.0, 3.0) == 32.0

# flow_for: the water's mean the radiators need, plus the rise
assert abs(M.flow_for(p, 3.0, 21.0) - (21.0 + M.water_steady(p, 3.0) + dt3 / 2)) < 1e-9
assert M.flow_for(p, 0.0, 21.0) == 21.0

# the fits on the water's mean: synthetic 5-minute data from the loop model (outlet = mean + ΔT/2 while heating,
# the outlet at the mean when stopped); the emitter fit finds u, the water fit the capacity
rnd = random.Random(5)
rows, t, x = [], 21.0, 8.0
for k in range(6 * 288):
    off = (k % 36) < 6                                                           # 30 min off every 3 h
    q = 0.0 if off else 3.0
    x2, _ = M.water_step(p, x, q, 1 / 12)
    w = t + 0.5 * (x + x2)
    rise = M.outlet_rise(p, q)
    rows.append({"ts": 1_700_000_000 + k * 300, "room": t, "q": q, "flow": round(w + rise + rnd.gauss(0, 0.05), 2),
                 "inlet": round(w - rise + rnd.gauss(0, 0.05), 2), "flow_min": None, "f": 0 if off else 20})
    x = x2
wm_new = F.fit_water_mass(rows, M.Params(**{**p.as_dict(), "water_mass": 0.0}), 15)
wm_old = F.fit_water_mass(rows, M.Params(**{**p_old.as_dict(), "water_mass": 0.0, "emitter_u": 0.107}), 15)
print("loop model:", {k: wm_new[k] for k in ("water_mass", "rmse")}, "outlet model:", {k: wm_old[k] for k in ("water_mass", "rmse")})
assert abs(wm_new["water_mass"] - 0.16) < 0.02 and wm_new["rmse"] < 0.15, wm_new
assert wm_new["rmse"] < wm_old["rmse"], (wm_new, wm_old)
hourly = [{"ts": 1_700_000_000 + h * 3600, "q": 3.0, "room": 21.0, "flow": 21.0 + M.water_steady(p, 3.0) + dt3 / 2,
           "inlet": 21.0 + M.water_steady(p, 3.0) - dt3 / 2} for h in range(48)]
res = F.FitResult()
pe = M.Params(**{**p.as_dict(), "emitter_u": 0.3})
F._fit_emitters(hourly, pe, res, [], 1.4)
assert abs(pe.emitter_u - p.emitter_u) < 1e-6, pe.emitter_u                     # u on the mean, not on the outlet
assert abs(F.room_heat_series(hourly, p)[hourly[0]["ts"]] - 3.0) < 1e-3     # steady: the emitters give the heat

# the plan: heating steps' flow (the outlet) is the water's mean + the rise; the water itself without it
steps = [O.Step(ts=k * 900.0, dt_h=0.25, price=(0.20 if 16 <= k < 32 else 0.45), t_out=4.0, wind=10.0, irr=0.0,
                tmin=20.5, target=21.0, tmax=21.6, hmin=20.0, hmax=22.0) for k in range(64)]
s = O.Settings(min_on_steps=1, min_off_steps=1)
pl = O.optimise(p, s, steps, 21.0, False, 21.0, x0=3.0)
assert pl.ok, pl.message
on = [r for r in pl.steps if r["q_set"] > 0]
assert on
for r in on:                                                                     # flow: the end of the step's outlet
    assert abs(r["flow"] - (r["water"] + M.outlet_rise(p, r["q"]))) < 0.15, r
pl_old = O.optimise(p_old, s, steps, 21.0, False, 21.0, x0=3.0)
assert pl_old.ok and all(abs(r["flow"] - r["water"]) < 0.11 for r in pl_old.steps if r["q_set"] > 0)
print(f"plan: €{pl.cost:.2f} ({pl.starts} starts), outlet model €{pl_old.cost:.2f} ({pl_old.starts} starts)")


# loop_dt_table: from the pump steering's duty per heat, else the user's duty, else the flow measured while
# heating, else the ΔT aimed for; None without an inlet reading
class Curve:
    duty_max = 100
    p0 = None

    def duties(self):
        return list(range(30, 101, 5))

    def flow(self, d):
        return 0.2 * d


class Stub(PM.PumpMixin):
    def __init__(self, **kw):
        self.sources = {"inlet": "sensor.inlet"}
        self.settings = {"control_pump": True, "pump_min_flow": 10.0, "pump_dt_k": 3.2}
        self.pump_curve, self.pump_base, self.plan, self.table_key, self._lpm_heating = None, None, None, None, None
        self.pump_live = PC.LiveTrim()             # the running correction (0.27, PumpMixin.__init__): none learned yet
        self.__dict__.update(kw)

    def params_set(self):
        return M.Params()


tb = Stub(pump_curve=Curve()).loop_dt_table()
for q, dt in tb:                                                                 # the lowest duty with ΔT ≤ 3.2, ≥ 10 l/min
    lpm = next(0.2 * d for d in range(30, 101, 5) if 0.2 * d >= 10.0 and PC.delta_t(q, 0.2 * d) <= 3.2 + 1e-9) \
        if PC.delta_t(q, 20.0) <= 3.2 else 20.0
    assert abs(dt - round(PC.delta_t(q, lpm), 3)) < 1e-9, (q, dt, lpm)
tb = Stub(pump_curve=Curve(), pump_base=60, settings={"control_pump": False, "pump_min_flow": 10.0, "pump_dt_k": 3.2}).loop_dt_table()
assert all(abs(dt - round(PC.delta_t(q, 12.0), 3)) < 1e-9 for q, dt in tb)
assert all(abs(dt - round(PC.delta_t(q, 12.3), 3)) < 1e-9 for q, dt in Stub(_lpm_heating=12.3).loop_dt_table())
assert all(dt == 3.2 for _, dt in Stub().loop_dt_table())
assert all(dt == 3.2 for _, dt in Stub(_lpm_heating=1.2).loop_dt_table())      # the slow pump of an off step: not used
assert Stub(sources={}).loop_dt_table() is None
print("water loop tests ok")
