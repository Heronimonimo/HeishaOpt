"""The heating water as the loop's mean (0.28): the outlet reads half the heat pump's ΔT above it while heating
(model.outlet_rise from Params.loop_dt), the water's mean from outlet and inlet (model.water_reading), the fits
on it, the plan's outlet, and the ΔT table from the pump (pumping.loop_dt_table)."""
import math, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
from parts_stub import flat
import importlib
M = importlib.import_module("wpo.models.house_model")
from unit_fixture import DefaultUnit  # noqa: E402
F = importlib.import_module("wpo.models.fit"); WL = importlib.import_module("wpo.models.water_loop_fit")
O = importlib.import_module("wpo.plan.optimizer")
PC = importlib.import_module("wpo.models.pump_model")
PM = importlib.import_module("wpo.heatpump.pump_live")

LPM = 12.3
TAB = [[q, PC.delta_t(q, LPM)] for q in PM.LOOP_DT_Q]
p = M.Params(heat_loss=0.22, thermal_mass=25.0, mass_coupling=2.7, internal_heat_gain=1.0, emitter_u=0.137, emitter_n=1.4, water_mass=0.16, loop_dt=TAB, unit=DefaultUnit(qmin=2.3, qmin_out=0.08))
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
wm_new = WL.Stretches(rows, p).result(p, 0.16)
p_107 = M.Params(**{**p_old.as_dict(), "emitter_u": 0.107})
wm_old = WL.Stretches(rows, p_107).result(p_107, 0.16)
print("loop model:", wm_new, "outlet model:", wm_old)
assert wm_new["rmse"] < 0.15 and wm_new["enough"], wm_new
assert wm_new["rmse"] < wm_old["rmse"], (wm_new, wm_old)
wl = WL.fit_water_loop(rows, M.Params(**{**p.as_dict(), "water_mass": 0.0}), p.emitter_n, False)
assert abs(wl["water_mass"] - 0.16) < 0.02 and abs(wl["emitter_u_fitted"] - p.emitter_u) / p.emitter_u < 0.03, wl   # u on the mean
hourly = [{"ts": 1_700_000_000 + h * 3600, "q": 3.0, "room": 21.0, "flow": 21.0 + M.water_steady(p, 3.0) + dt3 / 2,
           "inlet": 21.0 + M.water_steady(p, 3.0) - dt3 / 2} for h in range(48)]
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


# loop_dt_table: from the plan's pump flow per heat (step_physics.pump_choice), else the user's duty, else the flow
# measured while heating, else the ΔT aimed for; None without an inlet reading
class Curve:
    duty_max = 100
    p0 = None

    def duties(self):
        return list(range(30, 101, 5))

    def flow(self, d):
        return 0.2 * d


class Stub(PM.Pump):
    def __init__(self, **kw):
        flat(self)
        self.sources = {"inlet": "sensor.inlet"}
        self.settings = {"control_pump": True, "pump_min_flow": 10.0}
        self.pump_curve, self.pump_base, self.plan, self.model_code, self._lpm_heating = None, None, None, None, None
        self.pump_live = PC.LiveTrim()             # the running correction (0.27, Pump._pump_init): none learned yet
        self.__dict__.update(kw)

    def unit_model(self):
        return None                                 # no fitted model: the table without a pump choice

    def _usual_lpm(self):
        return 12.0

    def params_set(self):
        return M.Params()


tb = Stub(pump_curve=Curve()).loop_dt_table()
USUAL = [round(PC.delta_t(q, 12.0), 2) for q in PM.LOOP_DT_Q]
assert [dt for _, dt in tb] == USUAL, tb              # steered but no plan yet (no pump flow chosen): the usual flow
tb = Stub(pump_curve=Curve(), pump_base=60, settings={"control_pump": False, "pump_min_flow": 10.0}).loop_dt_table()
assert all(abs(dt - round(PC.delta_t(q, 12.0), 2)) < 1e-9 for q, dt in tb)
assert all(abs(dt - round(PC.delta_t(q, 12.3), 2)) < 1e-9 for q, dt in Stub(_lpm_heating=12.3).loop_dt_table())
assert [dt for _, dt in Stub().loop_dt_table()] == USUAL
assert [dt for _, dt in Stub(_lpm_heating=1.2).loop_dt_table()] == USUAL      # the slow pump of an off step: not used
assert Stub(sources={}).loop_dt_table() is None
print("water loop tests ok")
