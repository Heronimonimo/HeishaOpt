"""Min on time and Min off time are for the house's heating only (#142). The plan: heating may start straight away after a
hot-water run, a run may start within the min off time after heating, and the time off counts from the end of the
heating, also through a run. The steering (heating_run.py): the same from the readings."""
import importlib
import itertools
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T  # noqa: E402
from unit_fixture import DefaultUnit  # noqa: E402
M = importlib.import_module("wpo.models.house_model")
O = importlib.import_module("wpo.plan.optimizer")
TI = importlib.import_module("wpo.plan.timers")
TP = importlib.import_module("wpo.plan.tank_plan")
TM = importlib.import_module("wpo.models.tank_model").TankModel
HR = importlib.import_module("wpo.heatpump.heating_run")

ON, OFF, RUN = 4, 4, 2
p = M.Params(heat_loss=0.2, heat_loss_wind=0.0, thermal_mass=12.0, sun_heat_gain=0.0, sun_heat_gain_slow=0.0,
             internal_heat_gain=0.4, unit=DefaultUnit())
s = O.Settings(flow_max=45, min_on_steps=ON, min_off_steps=OFF)


def steps(n=40, t_out=3.0, price=lambda k: 0.30):
    return [O.Step(ts=k * 900.0, dt_h=0.25, price=price(k), t_out=t_out, wind=0.0, irr=0.0, tmin=20.8, hmin=20.5,
                   target=21.0, tmax=21.4, hmax=21.8, qmax=6.0, qmax_off=5.0) for k in range(n)]


def tank(st, t0, run0=0):
    model = TM(ok=True, loss_k=.15, use_h=[.2] * 24, capacity=.25, run_bands=[], runs=5, days=9,
               run_all={"t_out": None, "heat_kw": 4., "elec_kw": 1.3, "cop": None, "hz": 40., "length_h": 1., "runs": 5})
    tk = TP.tank_input(model, st, p, floor=40., target=49., top=50., min_run_min=RUN * 15, t0=t0)
    return tk._replace(run0=run0) if hasattr(tk, "_replace") else __import__("dataclasses").replace(tk, run0=run0)


def kinds(plan):
    """A letter per step: T a Tank run, H heating, . off."""
    assert plan.ok, plan.message
    return "".join("T" if r["tank"] else "H" if r["q_set"] > 0 else "." for r in plan.steps)


def check_min_times(k, before=""):
    """Every heating run in the plan is long enough, and every time without heating between two; a Tank run neither ends
    a heating run nor counts for it. before: the steps before the plan."""
    k = before + k
    runs = [(key, len(list(g))) for key, g in itertools.groupby(k)]
    # heating with only Tank runs in it is one run: the heating steps of it count
    heat, gap, was_off = 0, 0, True
    for i, (key, n) in enumerate(runs):
        if key == "H":
            if was_off and heat_seen[0]:
                assert gap >= OFF, ("off too short", k)
            heat = n if was_off else heat + n
            was_off, gap, heat_seen[0] = False, 0, True
        else:
            gap += n
            if key == "." and not was_off:
                assert heat >= ON, ("on too short", k)
                was_off = True


# a cold room, no heating long enough, a Tank run going on: heating straight after it
st = steps()
heat_seen = [False]
r = O.optimise(p, s, st, 20.6, True, tank=tank(st, 41.0, run0=1), run0=9, heating0=False)
k = kinds(r)
first = k.index("H")
assert k[:first] == "T" * first and 0 < first < 8, k
print("heating straight after hot water ok", k)

# a tank below its floor, heating stopped one step ago: the Tank run does not wait, the heating does
r = O.optimise(p, s, st, 20.9, False, tank=tank(st, 39.0), run0=1, heating0=False)
k = kinds(r)
assert k[0] == "T", k
assert "H" not in k[:OFF - 1], k
print("hot water within the min off time ok", k)

# one step of heating before a run took over: the plan still owes the other three; done: it may stop
warm = steps(t_out=14.0)
r = O.optimise(p, s, warm, 21.9, True, tank=tank(warm, 47.0, run0=1), run0=1, heating0=True)
k = kinds(r)
assert k.replace("T", "")[:ON - 1] == "H" * (ON - 1), k
r = O.optimise(p, s, warm, 21.9, True, tank=tank(warm, 47.0, run0=1), run0=ON, heating0=True)
assert "H" not in kinds(r)[:8], kinds(r)
print("min on time without the hot water ok", k)

# many plans: the minimum times hold for the heating, in every one
for n, (t_out, room, top, wave) in enumerate(itertools.product((-2.0, 6.0, 11.0), (20.6, 21.3), (39.5, 44.0), (3, 5))):
    st = steps(48, t_out, lambda k, w=wave: 0.3 + 0.15 * ((k // w) % 2))
    heat_seen = [False]
    check_min_times(kinds(O.optimise(p, s, st, room, False, tank=tank(st, top))))
print("minimum times in", n + 1, "plans ok")

# the timers themselves
times = TI.Timers(s, False, tank(st, 44.0), True)
assert times.heat_pump_in_run(0) == [1] and times.heat_pump_in_run(OFF - 1) == [OFF - 1]
assert times.heat_pump_in_run(OFF) == [OFF] and times.heat_pump_in_run(times.long_on) == [times.long_on, 0]

# ------------------------------------------------------------------------------------------------ the steering
HEAT, TANK, REST = {"q_set": 3.0}, {"q_set": 0.0, "tank": True}, {"q_set": 0.0}


def follow(*moments):
    """The heating run after these moments: (minute, compressor, valve on the tank, plan step)."""
    run = HR.HeatingRun()
    for minute, running, hot, step in moments:
        run.sample(minute * 60.0, running, hot, step)
    return tuple(None if v is None else v / 60 for v in (run.start, run.stop, run.interrupted))


# heating, a stop
assert follow((0, True, False, HEAT), (60, True, False, HEAT), (90, False, False, REST)) == (None, 90, None)
# heating, hot water, heating again: one run, the hot water left out of it
assert follow((0, True, False, HEAT), (60, True, True, TANK), (90, False, False, TANK), (95, False, False, HEAT),
              (100, True, False, HEAT)) == (40, None, None)
# heating, hot water, then off: the heating ended when the hot water began
assert follow((0, True, False, HEAT), (60, True, True, TANK), (90, False, False, TANK), (95, False, False, REST)) \
    == (None, 60, None)
# off, hot water, the compressor running on for a moment with the valve back: no heating run, no stop
assert follow((0, True, False, HEAT), (30, False, False, REST), (45, True, True, TANK), (75, True, False, REST),
              (77, False, False, REST)) == (None, 30, None)
# off, hot water, the plan wants heat: a heating run from then on
assert follow((0, False, False, REST), (45, True, True, TANK), (75, True, False, HEAT)) == (75, None, None)
# the compressor starts for hot water a moment before the valve turns: no heating run
assert follow((0, False, False, REST), (45, True, False, TANK), (46, True, True, TANK), (75, False, False, REST)) \
    == (None, None, None)
# hot water the heat pump starts itself while the plan heats: the heating goes on after it
assert follow((0, True, False, HEAT), (60, True, True, HEAT), (90, True, False, HEAT)) == (30, None, None)
print("heating runs from the readings ok")

# in the coordinator: the guard after hot water, and in the min off time after heating
hass, co = T.setup(T.fc)
pl, lv, now = co.planner, co.live, 1.0e6
co._started, lv._was_running, lv.dhw_now = 0.0, False, False
co.set_setting("min_off", 60.0)
lv.heating.start, lv.heating.stop, lv.heating.interrupted = None, now - 3 * 3600, None       # hot water ended just now
assert "guard" not in pl._guard_on_off(dict(HEAT), now)
lv.heating.stop = now - 1200                                                         # heating ended 20 minutes ago
assert pl._guard_on_off(dict(HEAT), now)["guard"].startswith("min off time: 40")
assert pl._guard_on_off(dict(TANK), now) == TANK                                     # hot water may run
lv.heating.start, lv.heating.stop, lv.heating.interrupted = now - 7200, None, now - 1800     # hot water in between
assert "guard" not in pl._guard_on_off(dict(HEAT), now)
print("the guard leaves hot water out ok")
