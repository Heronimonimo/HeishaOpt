"""Emitters that can barely give off the minimum load: within the minimum on time the water reaches its maximum, so the plan
may neither go on nor (by the minimum on time) stop. The heat pump stops by itself there; the plan does too, instead of
failing with "no feasible action" (found on 23 Dec 2026 with random houses, with and without a hot-water tank)."""
import importlib, math, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as S  # noqa: E402,F401  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
O = importlib.import_module("wpo.plan.optimizer")
M = importlib.import_module("wpo.models.house_model")
TM = importlib.import_module("wpo.models.tank_model")
TP = importlib.import_module("wpo.plan.tank_plan")

MIDNIGHT = time.mktime((2027, 1, 15, 0, 0, 0, 0, 0, -1))
unit = DefaultUnit(qmin=2.3, qmin_out=0.08, hz_kw0=0.0975, hz_kw1=0.004, hz_c=0.49, cop_part=0.2)
MAX_FLOW, MIN_ON = 45.0, 6
failed = {"without": 0, "with": 0}
for u in (0.082, 0.085, 0.0881, 0.091):                  # kW per K^n: at 45 °C water 2.7-3.0 kW, the minimum load 2.5-3.0
    p = M.Params(heat_loss=0.263, thermal_mass=34.3, mass_coupling=0.0, internal_heat_gain=0.7, emitter_u=u, emitter_n=1.1,
                 off_drop=0.2, unit=unit)
    s = O.Settings(flow_max=MAX_FLOW, min_on_steps=MIN_ON, min_off_steps=2, ramp=[(0.6, 0.7)])
    steps = [O.Step(ts=MIDNIGHT + k * 900, dt_h=0.25, price=0.25 + 0.12 * math.sin(k / 96 * 4 * math.pi + 6),
                    t_out=3.9 + 3.0 * math.sin((k / 4 - 9) / 24 * 2 * math.pi), wind=3.0, irr=0.0, tmin=20.5, target=21.0,
                    tmax=21.5, hmin=20.0, hmax=22.0) for k in range(96)]
    run = {"t_out": None, "heat_kw": 3.0, "elec_kw": 1.1, "cop": None, "hz": 40.0, "length_h": 0.75, "runs": 5}
    model = TM.TankModel(ok=True, loss_k=0.15, use_h=[0.3] * 24, capacity=0.25, run_bands=[], run_all=run, runs=5, days=9)
    tank = TP.tank_input(model, steps, p, floor=40.0, target=48.0, min_run_min=30, t0=44.8, top=53.0)
    for name, tk in (("without", None), ("with", tank)):
        pl = O.optimise(p, s, steps, 20.4, False, tank=tk)
        assert pl.ok and len(pl.steps) == 96, (u, name, pl.message)
        assert max(r["water"] for r in pl.steps) <= MAX_FLOW + 0.1 and min(r["t_room"] for r in pl.steps) > 19.0, (u, name)
        on = [r["q_set"] > 0 or bool(r.get("tank")) for r in pl.steps]
        starts = [k for k in range(1, 96) if on[k] and not on[k - 1]]
        for k in starts:                                 # a run shorter than the minimum on time ends at the maximum water
            n = next((j for j in range(k, 96) if not on[j]), 96) - k
            if k + n < 96 and n < MIN_ON:
                failed[name] += 1
                assert pl.steps[k + n - 1]["water"] > MAX_FLOW - 1.5, (u, name, k, n, pl.steps[k + n - 1]["water"])
print("runs ended at the maximum water temperature:", failed)
assert sum(failed.values()) > 0                          # the case is in here: it failed before the fix

# a power limit that leaves no heat for a while: no run is planned into it that ends before the minimum on time
p = M.Params(heat_loss=0.15, thermal_mass=15.0, internal_heat_gain=0.4, emitter_u=0.35, emitter_n=1.1, off_drop=0.2,
             water_mass=0.35, water_resistance=1.35, unit=DefaultUnit())
MIN_ON, LIMIT = 8, range(12, 17)
for t_out in (11.0, 13.0):
    steps = [O.Step(ts=1.8e9 + k * 900, dt_h=0.25, price=0.15 if 8 <= k < 12 else 0.4, t_out=t_out, wind=5.0, irr=0.0,
                    tmin=20.7, target=21.0, tmax=21.3, hmin=20.5, hmax=21.5) for k in range(48)]
    for k, st in enumerate(steps):
        st.t_nom = 21.0
        if k in LIMIT:
            st.qmax, st.p_limit = 0.0, 0.1
    pl = O.optimise(p, O.Settings(flow_max=40, min_on_steps=MIN_ON, min_off_steps=1), steps, 21.25, False)
    on = [r["q_set"] > 0 for r in pl.steps]
    runs = [(k, next((j for j in range(k, 48) if not on[j]), 48)) for k in range(48) if on[k] and not (k and on[k - 1])]
    assert pl.ok and runs and not any(on[k] for k in LIMIT), (t_out, runs)
    assert all(end - k >= MIN_ON or end == 48 for k, end in runs), (t_out, runs)
print("small emitters ok")
