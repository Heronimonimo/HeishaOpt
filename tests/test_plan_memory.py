"""The memory a plan's values take (values.py, #141: with a hot-water tank and longer minimum times 1.8 GB, and Home
Assistant was killed): within VALUES_MB, or what the milestones and the steps up to the next one need; exactly the same values and the same plan."""
import importlib, itertools, math, os, sys
from dataclasses import replace
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np
import test_coordinator_smoke as S  # noqa: E402,F401  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
O = importlib.import_module("wpo.plan.optimizer")
SS = importlib.import_module("wpo.plan.state_space")
RE = importlib.import_module("wpo.plan.reach")
OP = importlib.import_module("wpo.plan.options")
SV = importlib.import_module("wpo.plan.step_values")
VA = importlib.import_module("wpo.plan.values")
M = importlib.import_module("wpo.models.house_model")
T = importlib.import_module("wpo.plan.tank_plan")
TM = importlib.import_module("wpo.models.tank_model")
MB, KNOWN_MB = VA.VALUES_MB, VA.KNOWN_MB

# 1. the values alone: every step the same as with all of them kept, forwards and in any order, and never too many kept.
#    near: what Nearby has of them turns out not to do, every time
for n in (1, 5, 48, 96, 192, 200):
    for room, near in itertools.product((2, 8, 30, 60, 500), ((), range(n))):
        calls, most = [0], [0]

        def step(k, v):
            calls[0] += 1
            return v * 1.01 + k

        VA.VALUES_MB, VA.KNOWN_MB = room * 800 / 1e6, room * 400 / 1e6      # rows of 100 floats: 800 bytes
        end = np.arange(100.0)[None]
        full = [end]
        for k in range(n - 1, -1, -1):
            full.insert(0, full[0] * 1.01 + k)
        v = VA.Checkpoints(n, end, step, lambda k, value: None, near)
        assert v.fill(0, passing=True)
        least = 3 * math.isqrt(n) // 2 + 3
        assert len(v.kept) <= (max(room / 2, least / 3) if near else max(room, least)) + 1, (n, room, len(v.kept))
        assert v.bytes == sum(x.nbytes for x in v.kept.values())
        for k in range(1, n + 1):                      # as the forward pass reads them
            v.forget_before(k)
            assert v.fill(k) and np.array_equal(v.kept[k], full[k]), (n, room, k)
            most[0] = max(most[0], len(v.kept))
        # near: once more, as what Nearby has fails every time
        assert most[0] <= max(room, least) + 1 and calls[0] <= (3 if near else 2) * n, (n, room, most, calls)
VA.VALUES_MB, VA.KNOWN_MB = MB, KNOWN_MB
print("the values: the same with fewer kept ok")

# equal rows are kept once, and come back in their places; outside the area, and for an impossible state, there is no value
rng = np.random.default_rng(1)
p = M.Params(heat_loss=0.15, thermal_mass=15.0, internal_heat_gain=0.4, emitter_u=0.4, emitter_n=1.1, unit=DefaultUnit())
one = [O.Step(ts=1_800_000_000.0, dt_h=0.25, price=0.25, t_out=3.0, wind=5.0, irr=0.0, tmin=20.0, target=20.5, tmax=21.5, hmin=19.5,
              hmax=22.0)]
sp = SS.StateSpace(p, O.Settings(flow_max=45, min_on_steps=4, min_off_steps=2), one, 20.8)
area = RE.Area(2, 5, 10, 20)
bases = np.array([0, 2, 3, 5])
a = rng.random((len(bases), sp.ND, sp.NT, area.size)).astype(np.float32)
a[1], a[3] = a[0], OP.BIG
v = SV.StepValues.pack(sp, area, a, bases)
assert len(v.rows) <= 4 and v.nbytes == len(v.rows) * area.size * 4, v.rows.shape     # two different ones and impossible ones
full = v.full()
want = np.full((sp.NB, sp.NW, sp.G), np.inf, np.float32)
want[bases[:3], 2:5, 10:20] = a[:3, 0, 0].reshape(3, 3, 10)
assert np.array_equal(full, want.reshape(-1, sp.G))
for state in (0, sp.NW * 2 + 3, sp.NW * 5 + 4, sp.NW * 1 + 3):       # as the forward pass reads one: in other rooms on in a straight line
    row = np.array(v[state])
    assert np.array_equal(row[10:20], np.minimum(full[state], OP.BIG)[10:20]), state
    assert np.allclose(np.diff(row[:12]), row[11] - row[10]) and np.allclose(np.diff(row[18:]), row[19] - row[18]), state
print("equal rows kept once ok")

# 2. a plan with a tank: the same with all values kept as with the fewest
p = M.Params(heat_loss=0.15, thermal_mass=15.0, internal_heat_gain=0.4, emitter_u=0.4, emitter_n=1.1, off_drop=0.1, unit=DefaultUnit())
steps = [O.Step(ts=1_800_000_000.0 + k * 900, dt_h=0.25, price=0.25 + 0.1 * math.sin(k / 9), t_out=3.0, wind=5.0, irr=0.0,
                tmin=20.0, target=20.5, tmax=21.5, hmin=19.5, hmax=22.0) for k in range(48)]
tank = T.tank_input(TM.TankModel(ok=True, loss_k=0.15, use_h=[0.2] * 24, capacity=0.25, run_bands=[], run_all={
    "t_out": None, "heat_kw": 3.0, "elec_kw": 1.1, "cop": None, "hz": 40.0, "length_h": 1.0, "runs": 5}, runs=5, days=9),
    steps, p, floor=40.0, target=48.0, min_run_min=30, t0=44.0)
for tk in (None, tank):
    plans = []
    for mb in (1e6, 0.001):
        VA.VALUES_MB = mb
        plans.append(O.optimise(p, O.Settings(flow_max=45, min_on_steps=4, min_off_steps=2), steps, 20.8, False, None, False, 0.0,
                                None, False, tk))
    a, b = plans
    assert a.ok and a.steps == b.steps and a.cost == b.cost and a.tank_runs == b.tank_runs, tk is not None
VA.VALUES_MB = MB
print("the plan: the same with fewer values kept ok")

# 3. in half precision (float32) the plan costs the same to a tenth of a cent, with the same starts. Shown once (25 Dec 2026);
#    not in every run (owner): run this file with --float32 after a change to the backward pass's arithmetic
if "--float32" in sys.argv:
    from plan_reference import set_real
    assert SS.REAL is np.float32
    for tk in (None, tank):
        for shift in (0, 20, 45):
            st = [replace(x, price=0.25 + 0.1 * math.sin((k + shift) / 9)) for k, x in enumerate(steps)]
            pl = {}
            for real in (np.float32, np.float64):
                set_real(real)
                pl[real] = O.optimise(p, O.Settings(flow_max=45, min_on_steps=4, min_off_steps=2), st, 20.8, False, None, False, 0.0, None,
                                      False, tk)
            a, b = pl.values()
            assert a.ok and abs(a.cost - b.cost) < 1e-3 and (a.starts, a.tank_runs) == (b.starts, b.tank_runs), (a.cost, b.cost, shift)
    set_real(np.float32)
    print("the plan in float32: the same cost and starts ok")
