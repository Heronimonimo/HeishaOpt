"""A plan works out only the states that matter (reach.py): what it can get to, in the rooms where it is expected. The same
plan as from every state, over many different houses, settings and starts, with few values kept (so most steps are worked
out a second time, from where the plan is by then); and when an area proves too small, everything is worked out and the
plan is still the same.
The quick search for the best heat (heat_search.HeatSearch) gives a plan as cheap as with every heat tried.
`python tests/test_plan_reach.py 200` tries that many cases (after a change to either)."""
import importlib, os, random, sys
from dataclasses import replace
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as S  # noqa: E402,F401  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
O = importlib.import_module("wpo.plan.optimizer")
RE = importlib.import_module("wpo.plan.reach")
HS = importlib.import_module("wpo.plan.heat_search")
from plan_reference import read_every_heat  # noqa: E402
VA = importlib.import_module("wpo.plan.values")
PR = importlib.import_module("wpo.plan.plan_rows")
M = importlib.import_module("wpo.models.house_model")
T = importlib.import_module("wpo.plan.tank_plan")
TM = importlib.import_module("wpo.models.tank_model")

WHOLE = [0]                             # how often every state had to be worked out after all
PLAN_VALUES, work_out_whole = O.PlanValues, VA.PlanValues._work_out_whole


def counted(self, k):
    WHOLE[0] += 1
    return work_out_whole(self, k)


VA.PlanValues._work_out_whole = counted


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
        s = replace(s, hybrid=True, hybrid_parallel=rnd.random() < .5, source_room=rnd.random() < .4, boiler_min_kw=2.0, boiler_max_kw=8.0,
                      src_min_on_steps=rnd.choice([None, 1, 3]), src_min_off_steps=rnd.choice([None, 2]))
    tank = None
    if rnd.random() < .6:
        tank = T.tank_input(TM.TankModel(ok=True, loss_k=.15, use_h=[.2] * 24, capacity=.25, run_bands=[], run_all={
            "t_out": None, "heat_kw": 3.0, "elec_kw": 1.1, "cop": None, "hz": 40.0, "length_h": 1.0, "runs": 5}, runs=5, days=9),
            steps, p, floor=40.0, target=48.0, min_run_min=rnd.choice([15, 30, 60]), t0=rnd.uniform(38, 50), top=rnd.choice([None, 52.0]))
        tank = replace(tank, run0=rnd.choice([0, 0, 1, 3]))
    on0 = rnd.random() < .5
    return p, s, steps, rnd.uniform(19.0, 23.0), on0, 20.8 if p.mass_coupling else None, s.hybrid and rnd.random() < .5, \
        rnd.choice([0.0, -.1]), rnd.choice([None, 3.0, 12.0]), rnd.random() < .3, tank, rnd.choice([None, 0, 1, 3])


CHOSEN, PLAN_FROM = [None], O.plan_from


def plan_from(sp, chosen):
    CHOSEN[0] = sp, chosen
    return PLAN_FROM(sp, chosen)


O.plan_from = plan_from


def weighed(a):
    """€: the last plan as the plan weighs it: electricity, comfort, starts, the room and the tank short at the end."""
    (sp, chosen), tie, tank = CHOSEN[0], importlib.import_module("wpo.plan.options").START_TIE_KWH, a[10]
    pen, ran = a[1].below_min_penalty, tank is not None and tank.run0 > 0
    before, total = None if tank is None else tank.t0, 0.0
    for c in chosen:
        o, run = c.option, c.option.tank is not None and c.option.tank.run
        total += o.stage.cost + o.stage.comfort + tie * c.step.price * (bool(o.starts) + (run and not ran))
        if tank is not None:
            total += pen * max(0.0, tank.floor - before) * c.step.dt_h
        before, ran = o.after.tank, run
    end = chosen[-1].option.after
    total += sp.pen_lo * max(0.0, a[2][-1].target - end.room)
    return total if tank is None else total + tank.end_k * max(0.0, tank.target - end.tank)


def plan(a, reach):
    O.PlanValues = made if reach else lambda sp, steps, mass, end, *_: PLAN_VALUES(sp, steps, mass, end)
    r = O.optimise(*a)
    return r.ok, r.message, r.cost, r.starts, r.tank_runs, r.steps


PASSES = [0]


def made(*args):
    PASSES[0] += 1
    return PLAN_VALUES(*args)


MB, VA.VALUES_MB, BEST = VA.VALUES_MB, .001, HS.HeatSearch.best
N = int(sys.argv[1]) if len(sys.argv) > 1 else 12
ok = 0
for i in range(N):
    a = case(random.Random(i))
    x, y = plan(a, True), plan(a, False)
    assert x == y, (i, x[:5], y[:5])
    ok += x[0]
    HS.HeatSearch.best = read_every_heat              # not only where a few heats and states point to
    z = plan(a, True)
    HS.HeatSearch.best = BEST
    assert x[0] == z[0] and x[3:5] == z[3:5] and (not x[0] or abs(x[2] - z[2]) < 5e-4), (i, x[:5], z[:5])
print(f"only the states that matter: the same plan, {N} cases ({ok} with a plan), {WHOLE[0]} times everything after all")
assert ok > .7 * N and WHOLE[0] <= .15 * N, (ok, WHOLE)

# areas that are too small (as if nothing changed in a step) are noticed, and the plan is still right
areas, after, WHOLE[0] = RE.Reach.areas, RE.Reach.after, 0


def small(self, *a):
    RE.Reach.after = lambda self, physics, *bounds: bounds
    try:
        return areas(self, *a)
    finally:
        RE.Reach.after = after


RE.Reach.areas = small
for i in range(min(N, 5)):
    a = case(random.Random(i))
    assert plan(a, True) == plan(a, False), i
RE.Reach.areas, VA.VALUES_MB = areas, MB
assert WHOLE[0] >= 3, WHOLE
print("an area too small: everything worked out, the same plan ok")

# a plan made again 15 minutes later is worked out along the previous plan's path (reach.Corridor) and keeps the values around
# it (values.Nearby): the same plan (seldom another one, never dearer), hardly a step worked out twice. Far from that path (another room, tank and prices): a second time
# in a wider corridor, and still the same plan
calls, step_of = [0], VA.BackwardPass.step


def counting(self, *args):
    calls[0] += 1
    found = step_of(self, *args)
    if found is not None and found.area.g0 > 0:        # else the straight line would make ever colder rooms ever cheaper
        rooms = found.rows.reshape(-1, found.area.g1 - found.area.g0)
        assert (rooms[:, 0] >= rooms[:, 1]).all()
    return found


VA.BackwardPass.step, VA.VALUES_MB = counting, 0.001
twice, wider, other = {True: 0, False: 0}, 0, 0
for i in range(N):
    a = list(case(random.Random(i)))
    first = O.optimise(*a)
    if not first.ok or a[1].hybrid:
        continue
    row, path, tk = first.steps[0], {x["ts"]: PR.nominal(a[0], x) for x in first.steps}, a[10]
    if row["water"] is None:
        continue
    far = 1.0 if i % 5 == 4 else 0.0
    a[2] = [replace(st, t_out=st.t_out + 0.2, price=st.price * (1 + 0.5 * far * (k % 7 > 3)), **path[st.ts])
            for k, st in enumerate(a[2][1:])]
    a[3], a[4], a[8], a[11] = row["t_room"] + 0.03 + far, row["q"] > 0, max(0.0, path[row["ts"]]["x_nom"]), None
    if tk is not None:
        a[10] = replace(tk, t0=row["tank_temp"] - 0.3 - 4 * far, run0=0, **{
            key: getattr(tk, key)[1:] for key in ("fall", "gain", "pel0", "pel1", "pel2", "heat", "fall2")})
    whole = plan(a, False)
    least = weighed(a) if whole[0] else 0.0
    for near in (True, False):
        calls[0], PASSES[0], b = 0, 0, list(a)
        b[2] = a[2] if near else [replace(st, x_nom=None) for st in a[2]]
        got = plan(b, True)
        if got != whole:
            other += 1
            assert got[:2] == whole[:2] and weighed(b) <= least + 1e-6, (i, near, weighed(b), least)
        twice[near] += 0 if far else calls[0] - PASSES[0] * len(a[2])
        wider += PASSES[0] > 1
O.PlanValues = PLAN_VALUES
assert twice[True] < 0.2 * twice[False] and wider and other <= max(2, .06 * N), (twice, wider, other)
print("a plan made again: the same, steps worked out twice", twice, "in a wider corridor", wider)

# where the previous plan's path is followed: up to the first step with a new price (Nearby.known)
p, s = M.Params(heat_loss=.15, thermal_mass=15., internal_heat_gain=.4, emitter_u=.35, emitter_n=1.1, water_mass=.35, unit=DefaultUnit()), O.Settings()
steps = [O.Step(ts=1.8e9 + 900 * k, dt_h=.25, price=.25, t_out=3., wind=5., irr=0., tmin=20.7, target=21., tmax=21.3, hmin=20.5, hmax=21.5,
                t_nom=21., x_nom=6., price_nom=.25 if k < 10 else .30) for k in range(16)]


def known(steps):
    sp = importlib.import_module("wpo.plan.state_space").StateSpace(p, s, steps, 21.)
    sp.prepare(steps, {})
    return VA.Nearby(sp, steps, None, RE.start_state(sp, steps[0], 21., 6., 0., False, False, None, None)).known


assert known(steps) == set(range(2, 12)), known(steps)
assert known([replace(st, price_nom=None) for st in steps]) == set()
print("the previous plan's path: known up to the first new price ok")

# a Tank run at another time than in the previous plan: the tank is elsewhere for hours, so nodes further from its path are kept too
steps = [replace(st, price=.2 + .1 * (k % 24 > 11), price_nom=None, t_nom=None, x_nom=None) for k, st in enumerate(steps * 3)]
steps = [replace(st, ts=1.8e9 + 900 * k) for k, st in enumerate(steps)]
tank = T.tank_input(TM.TankModel(ok=True, loss_k=.15, use_h=[.2] * 24, capacity=.25, run_bands=[], run_all={
    "t_out": None, "heat_kw": 3.0, "elec_kw": 1.1, "cop": None, "hz": 40.0, "length_h": 1.0, "runs": 5}, runs=5, days=9), steps, p, floor=40.0,
    target=48.0, min_run_min=30, t0=44.0)
first = O.optimise(p, s, steps, 21., False, None, False, 0., 3., False, tank)
again = [replace(st, price=.2 + .1 * (k % 24 < 8), **PR.nominal(p, row)) for k, (st, row) in enumerate(zip(steps, first.steps))]
KB, made = VA.NEAR_KB, {}
for VA.NEAR_KB in (KB, 0):
    calls[0] = 0
    made[VA.NEAR_KB] = O.optimise(p, s, again, 21., False, None, False, 0., 3., False, tank).steps, calls[0]
VA.NEAR_KB = KB
assert made[KB][0] == made[0][0] and made[KB][1] < made[0][1], (made[KB][1], made[0][1])
VA.BackwardPass.step, VA.VALUES_MB = step_of, MB
print(f"a Tank run at another time: {made[KB][1]} instead of {made[0][1]} steps worked out ok")

# full heat just before a dear step: the cost over the heat has two valleys there, so the search for the best heat has to
# keep full heat in the choice (options.best_heat; without it this plan cost 3.39 €, the room cold in the dear hour)
p = M.Params(heat_loss=.328, heat_loss_wind=.002, thermal_mass=3., internal_heat_gain=.505, off_drop=.25, water_mass=.15,
             emitter_u=.2214, emitter_n=1.3, sun_heat_gain=0., unit=DefaultUnit(qmin=4, qmax0=12, qmax1=.2))
steps = [O.Step(ts=1.8e9 + 3600 * k, dt_h=1.0, price=1.5 if k == 5 else .2, t_out=0.0, wind=5.0, irr=0.0, tmin=20.0, target=20.5,
                tmax=21.5 if k in (0, 5) else 23.0, hmin=19.5, hmax=22.0 if k in (1, 4) else 24.0) for k in range(6)]
SS = importlib.import_module("wpo.plan.state_space")
nodes, SS.WATER_NODES = SS.WATER_NODES, [0, 1, 2, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7, 7.5, 8, 10, 12, 14, 16, 19, 24]   # the two valleys show on these
r = O.optimise(p, O.Settings(flow_max=55, min_on_steps=2, min_off_steps=1), steps, 19.556, False)
SS.WATER_NODES = nodes
assert r.ok and r.cost < 2.3 and r.steps[4]["q_set"] == 12.0 and r.steps[5]["q_set"] == 0, (r.cost, [x["q_set"] for x in r.steps])
print("full heat before a dear step ok", round(r.cost, 3))
