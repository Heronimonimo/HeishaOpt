"""The memory a plan's values take (optimizer._Values, #141: with a hot-water tank and longer minimum times 1.8 GB, and Home
Assistant was killed): within VALUES_MB, or the least two levels allow; exactly the same values and the same plan."""
import importlib, math, os, sys
from dataclasses import replace
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np
import test_coordinator_smoke as S  # noqa: E402,F401  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
O = importlib.import_module("wpo.plan.optimizer")
M = importlib.import_module("wpo.models.house_model")
T = importlib.import_module("wpo.plan.tank_plan")
TM = importlib.import_module("wpo.models.tank_model")
MB = O.VALUES_MB

# 1. the values alone: every step the same as with all of them kept, forwards and in any order, and never too many kept
for n in (1, 5, 48, 96, 192, 200):
    for room in (2, 8, 30, 60, 500):
        calls, most = [0], [0]

        def step(k, v):
            calls[0] += 1
            return v * 1.01 + k

        O.VALUES_MB = room * 800 / 1e6                 # rows of 100 floats: 800 bytes
        end = np.arange(100.0)[None]
        full = [end]
        for k in range(n - 1, -1, -1):
            full.insert(0, full[0] * 1.01 + k)
        v = O._Values(n, end, step, (1, 1, 1, 100))
        least = 2 * (math.isqrt(n) + 1) + 2
        assert len(v) == n + 1 and len(v.kept) <= max(room, least) + 1, (n, room, len(v.kept))
        assert v.bytes == sum(x[1].nbytes for x in v.kept.values())
        for k in range(1, n + 1):                      # as the forward pass reads them
            assert np.array_equal(v[k], full[k]), (n, room, k)
            most[0] = max(most[0], len(v.kept))
        assert most[0] <= max(room, least) + 1 and calls[0] <= 2 * n, (n, room, most, calls)
        for k in (0, n, n // 2, n // 3, 0):
            assert np.array_equal(v[k], full[k]), (n, room, k)
O.VALUES_MB = MB
print("the values: the same with fewer kept ok")

# equal blocks are kept once, and come back in their places (an impossible state is INF)
rng = np.random.default_rng(1)
nb, nw, nt, g = 6, 3, 4, 5
a = rng.random((nb, nw, nt, g)).astype(np.float32)
a[2], a[5, :, 1], a[3, :, 2] = a[0], a[4, :, 1], np.inf
a[1, :, 3] = np.inf
v = O._Values(1, a.reshape(-1, g), lambda k, x: x, (nb, nw, nt, g))
assert np.array_equal(v[0], a.reshape(-1, g)) and np.array_equal(v[1], a.reshape(-1, g))
assert len(v.kept[0][1]) == nb * nt - nt - 1 - 1, len(v.kept[0][1])
print("equal blocks kept once ok")

# with much free memory a plan's own process keeps more, never less than VALUES_MB (keep_mb)
import tempfile  # noqa: E402
with tempfile.TemporaryDirectory() as d:
    def system(avail_mb=None, limit=None, used=0):
        for name, text in (("proc/meminfo", None if avail_mb is None else f"MemTotal: 9 kB\nMemAvailable:  {avail_mb * 1000} kB\n"),
                           ("sys/fs/cgroup/memory.max", limit), ("sys/fs/cgroup/memory.current", str(used))):
            f = os.path.join(d, name)
            os.makedirs(os.path.dirname(f), exist_ok=True)
            if os.path.exists(f):
                os.remove(f)
            if text is not None:
                with open(f, "w", encoding="ascii") as h:
                    h.write(text)
        return real(d)
    real = O.free_mb
    assert system() is None and system(3000, "max") == 3000 and system(3000, "900000000", 400000000) == 500
    assert system(3000, "4", 9) == 0
    for roomy, avail, want in ((False, 8000, MB), (True, None, MB), (True, 100, MB), (True, 2000, 500), (True, 64000, O.VALUES_MAX_MB)):
        O.roomy, O.free_mb = roomy, lambda: system(avail)
        assert O.keep_mb() == want, (roomy, avail, O.keep_mb())
    O.roomy, O.free_mb = False, real
print("more memory where much is free ok")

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
        O.VALUES_MB = mb
        plans.append(O.optimise(p, O.Settings(flow_max=45, min_on_steps=4, min_off_steps=2), steps, 20.8, False, None, False, 0.0,
                                None, False, tk))
    a, b = plans
    assert a.ok and a.steps == b.steps and a.cost == b.cost and a.tank_runs == b.tank_runs, tk is not None
O.VALUES_MB = MB
print("the plan: the same with fewer values kept ok")

# 3. in half precision (float32) the plan costs the same to a tenth of a cent, with the same starts. Shown once (25 Dec 2026);
#    not in every run (owner): run this file with --float32 after a change to the backward pass's arithmetic
if "--float32" in sys.argv:
    assert O.REAL is np.float32
    for tk in (None, tank):
        for shift in (0, 20, 45):
            st = [replace(x, price=0.25 + 0.1 * math.sin((k + shift) / 9)) for k, x in enumerate(steps)]
            pl = {}
            for real in (np.float32, np.float64):
                O.REAL = real
                pl[real] = O.optimise(p, O.Settings(flow_max=45, min_on_steps=4, min_off_steps=2), st, 20.8, False, None, False, 0.0, None,
                                      False, tk)
            a, b = pl.values()
            assert a.ok and abs(a.cost - b.cost) < 1e-3 and (a.starts, a.tank_runs) == (b.starts, b.tank_runs), (a.cost, b.cost, shift)
    O.REAL = np.float32
    print("the plan in float32: the same cost and starts ok")
