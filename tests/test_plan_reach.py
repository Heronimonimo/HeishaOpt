"""A plan works out only the states it can get to (optimizer._live, _Reach): the same plan as from every state, over many
different houses, settings and starts, with few values kept (so most steps are worked out a second time, from where the
plan is by then); and when an area proves too small, everything is worked out and the plan is still the same.
`python tests/test_plan_reach.py 200` tries that many cases (after a change to either)."""
import importlib, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as S  # noqa: E402,F401  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
O = importlib.import_module("wpo.plan.optimizer")
M = importlib.import_module("wpo.models.house_model")
T = importlib.import_module("wpo.plan.tank_plan")
TM = importlib.import_module("wpo.models.tank_model")

WHOLE = [0]                             # how often every state had to be worked out after all
work = O._Values._work


def counted(self, start):
    WHOLE[0] += start is None and self.reach is not None
    return work(self, start)


O._Values._work = counted


def case(rnd):
    """The arguments of optimise() for one random plan."""
    p = M.Params(heat_loss=rnd.uniform(.08, .35), thermal_mass=rnd.choice([5., 12., 25., 60.]), internal_heat_gain=rnd.uniform(0, 1),
                 mass_coupling=rnd.choice([0., 0., 2.7]), emitter_u=rnd.uniform(.06, .5), emitter_n=rnd.choice([1.1, 1.3]),
                 off_drop=rnd.choice([0., .1, .25]), water_mass=rnd.choice([0., .3, 1.5]), unit=DefaultUnit())
    n, t_out, dt0 = rnd.choice([20, 32]), rnd.uniform(-10, 14), rnd.choice([.25, .1])
    steps = [O.Step(ts=1_800_000_000.0 + k * 900, dt_h=.25 if k else dt0, price=rnd.choice([-.05, .1, .25, .45]), t_out=t_out, wind=5.0,
                    irr=0.0, tmin=20.5, target=21.0, tmax=21.6, hmin=20.0, hmax=22.2) for k in range(n)]
    s = O.Settings(flow_max=rnd.choice([33, 40, 55]), min_on_steps=rnd.choice([1, 2, 4, 6]), min_off_steps=rnd.choice([1, 2, 4]),
                   ramp=rnd.choice([None, [(.5, .6)]]))
    if rnd.random() < .3:
        s = O.replace(s, hybrid=True, hybrid_parallel=rnd.random() < .5, source_room=rnd.random() < .4, boiler_min_kw=2.0, boiler_max_kw=8.0,
                      src_min_on_steps=rnd.choice([None, 1, 3]), src_min_off_steps=rnd.choice([None, 2]))
    tank = None
    if rnd.random() < .6:
        tank = T.tank_input(TM.TankModel(ok=True, loss_k=.15, use_h=[.2] * 24, capacity=.25, run_bands=[], run_all={
            "t_out": None, "heat_kw": 3.0, "elec_kw": 1.1, "cop": None, "hz": 40.0, "length_h": 1.0, "runs": 5}, runs=5, days=9),
            steps, p, floor=40.0, target=48.0, min_run_min=rnd.choice([15, 30, 60]), t0=rnd.uniform(38, 50), top=rnd.choice([None, 52.0]))
        tank = O.replace(tank, run0=rnd.choice([0, 0, 1, 3]))
    on0 = rnd.random() < .5
    return p, s, steps, rnd.uniform(19.0, 23.0), on0, 20.8 if p.mass_coupling else None, s.hybrid and rnd.random() < .5, \
        rnd.choice([0.0, -.1]), rnd.choice([None, 3.0, 12.0]), rnd.random() < .3, tank, rnd.choice([None, 0, 1, 3])


def plan(a, reach):
    O.reach = reach
    r = O.optimise(*a)
    return r.ok, r.message, r.cost, r.starts, r.tank_runs, r.steps


MB, O.VALUES_MB = O.VALUES_MB, .001
N = int(sys.argv[1]) if len(sys.argv) > 1 else 12
ok = 0
for i in range(N):
    a = case(random.Random(i))
    x, y = plan(a, True), plan(a, False)
    assert x == y, (i, x[:5], y[:5])
    ok += x[0]
print(f"only the states a plan can get to: the same plan, {N} cases ({ok} with a plan), {WHOLE[0]} times everything after all")
assert ok > .7 * N and WHOLE[0] <= .15 * N, (ok, WHOLE)

# areas that are too small (as if nothing changed in a step) are noticed, and the plan is still right
areas, after, WHOLE[0] = O._Reach.areas, O._Reach.after, 0


def small(self, *a):
    O._Reach.after = lambda self, pr, ta, tb, xa, xb: (ta, tb, xa, xb)
    try:
        return areas(self, *a)
    finally:
        O._Reach.after = after


O._Reach.areas = small
for i in range(min(N, 5)):
    a = case(random.Random(i))
    assert plan(a, True) == plan(a, False), i
O._Reach.areas, O.VALUES_MB, O.reach = areas, MB, True
assert WHOLE[0] >= 3, WHOLE
print("an area too small: everything worked out, the same plan ok")
