"""The plan starts from the time the heat pump has already been on or off (#83): with a Min on time of 60 minutes
(4 steps) and a run that started 15 minutes ago, a warm room still gets 3 more steps on (at minimum load), as the
steering holds it; before, every plan took the run as done with its min on time and showed off. The same for
Min off time. run0 None: on or off long enough (as before)."""
import importlib
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub  # noqa: E402

ha_stub.install()
pkg = types.ModuleType("wpo")
pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]
sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402
M = importlib.import_module("wpo.models.house_model")
O = importlib.import_module("wpo.plan.optimizer")

s = O.Settings(min_on_steps=4, min_off_steps=4)
p = M.Params(heat_loss=0.25, heat_loss_wind=0.0, thermal_mass=30.0, sun_heat_gain=0.0, sun_heat_gain_slow=0.0,
             internal_heat_gain=1.2, unit=DefaultUnit())
steps = [O.Step(ts=k * 900.0, dt_h=0.25, price=0.30, t_out=14.0, wind=0.0, irr=0.0, tmin=20.5, hmin=20.2, target=21.0,
                tmax=21.5, hmax=21.8, qmax=5.9, qmax_off=4.2) for k in range(48)]
on = lambda plan: [r["q_set"] > 0 for r in plan.steps[:6]]     # noqa: E731

# a warm room with the heat pump running: long enough on, the plan stops it now
warm = O.optimise(p, s, steps, 21.5, True)
assert warm.ok and not on(warm)[0], on(warm)
# one step into a 4-step min on time: 3 more steps on, as the steering holds it
young = O.optimise(p, s, steps, 21.5, True, run0=1)
assert young.ok and on(young)[:3] == [True] * 3, on(young)
assert O.optimise(p, s, steps, 21.5, True, run0=4).steps[0]["q_set"] == 0      # the min on time done
# a cold room with the heat pump off: long enough off, the plan starts it now; one step into a 4-step min off: 3 more off
cold = O.optimise(p, s, steps, 20.3, False)
assert cold.ok and on(cold)[0], on(cold)
fresh = O.optimise(p, s, steps, 20.3, False, run0=1)
assert fresh.ok and on(fresh)[:3] == [False] * 3, on(fresh)
print("min on / off from the run so far ok", on(young), on(fresh))

# the planner's count from the live start / stop: the run that started at 16:00 and the plan from 16:15 (#83)
import test_coordinator_smoke as T  # noqa: E402
hass, co = T.setup(T.fc)
pl, lv = co.planner, co.live
co._started = 0.0
st = [types.SimpleNamespace(ts=58500.0), types.SimpleNamespace(ts=59400.0)]          # 16:15, 16:30
run, lv._was_running = lv.heating, True
run.start = 57600.0                                                                  # started 16:00
assert pl._run_steps(st, True) == (1, True)
run.start = 57900.0                                                                  # 16:05: a part step counts whole
assert pl._run_steps(st, True) == (1, True)
run.start = 58500.0                                                                  # starts with the first step
assert pl._run_steps(st, True) == (0, True)
run.start, run.interrupted = 56700.0, 57600.0           # 15:45, hot water since 16:00: a quarter of an hour of heating
assert pl._run_steps(st, True) == (1, True)
run.start, run.interrupted, run.stop = None, None, 55800.0       # hot water now, no heating since 15:30: 3 steps
assert pl._run_steps(st, True) == (3, False)
lv._was_running = False                                                              # off since 15:30: 3 steps
assert pl._run_steps(st, False) == (3, False)
assert pl._run_steps(st, True) == (None, None)                                       # started a moment ago
co._started = 57000.0                                                                # a stop seen right after the start
assert pl._run_steps(st, False) == (None, False)
print("run steps from the live start and stop ok")
