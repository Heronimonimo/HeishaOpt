"""The plan at the most extreme settings the panel allows (#141: b51 made the water grid 5x finer, and with hot water and
long minimum times a plan took 3.7 GB; nothing tested that combination). Every combination of the lowest, default and
highest value of the settings that size a plan: within the memory limit, or refused with a message. Then the peak memory
and the time of real plans in a process of their own, at the limit. A new state or a finer grid that costs too much
fails here."""
import importlib, itertools, json, math, os, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as S  # noqa: E402,F401  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
O = importlib.import_module("wpo.plan.optimizer")
SS = importlib.import_module("wpo.plan.state_space")
VA = importlib.import_module("wpo.plan.values")
M = importlib.import_module("wpo.models.house_model")
T = importlib.import_module("wpo.plan.tank_plan")
TM = importlib.import_module("wpo.models.tank_model")

PEAK_MB = 550                          # a whole plan process, Python and NumPy included
BASE_MB, WORK_STEPS = 100, 5           # on top of the values: Python and NumPy, and a step's own arrays (as many times its values)
STEPS = 192                            # 48 h of 15 min
P = M.Params(heat_loss=0.15, thermal_mass=15.0, internal_heat_gain=0.4, emitter_u=0.4, emitter_n=1.1, off_drop=0.1, unit=DefaultUnit())


def case(c, n):
    """(settings, steps, tank) of one combination, as the coordinator makes them (plan/replan.py)."""
    steps = [O.Step(ts=1_800_000_000.0 + k * 900, dt_h=0.25, price=0.25 + 0.1 * math.sin(k / 9), t_out=3.0, wind=5.0, irr=0.0,
                    tmin=21 - c["band"] - c["night"], target=21.0, tmax=21 + c["band"], hmin=21 - c["hard"] - c["night"],
                    hmax=21 + c["hard"]) for k in range(n)]
    tank = None
    if c["hot"]:
        tank = T.tank_input(TM.TankModel(ok=True, loss_k=0.15, use_h=[0.2] * 24, capacity=0.25, run_bands=[], run_all={
            "t_out": None, "heat_kw": 3.0, "elec_kw": 1.1, "cop": None, "hz": 40.0, "length_h": 1.0, "runs": 5}, runs=5, days=9),
            steps, P, floor=c["floor"], target=c["top"] - 1.0, min_run_min=c["run"], t0=44.0, top=c["top"])
        assert tank is not None
    q = lambda m: max(1, math.ceil(m / 15))            # noqa: E731
    s = O.Settings(flow_max=c["flow"], min_on_steps=q(c["on"]), min_off_steps=q(c["off"]), ramp=[(0.5, 0.6)], hybrid=c["hybrid"],
                   hybrid_parallel=c["hybrid"], src_min_on_steps=q(c["src_on"]) if c["src_on"] else None,
                   src_min_off_steps=q(c["src_off"]) if c["src_off"] else None)
    return s, steps, tank


def peak_mb() -> float:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes as W

        class C(ctypes.Structure):
            _fields_ = [("cb", W.DWORD), ("pf", W.DWORD)] + [(x, ctypes.c_size_t) for x in ("peak", "ws", "a", "b", "c", "d", "e", "f")]
        k, c = ctypes.windll.kernel32, C()
        c.cb, k.GetCurrentProcess.restype = ctypes.sizeof(C), W.HANDLE
        k.K32GetProcessMemoryInfo.argtypes = [W.HANDLE, ctypes.c_void_p, W.DWORD]
        k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return c.peak / 1e6
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e3 / (1000 if sys.platform == "darwin" else 1)


if len(sys.argv) > 1:                                  # a plan in a process of its own: its peak and time
    c, n = json.loads(sys.argv[1]), int(sys.argv[2])
    s, steps, tank = case(c, n)
    t = time.perf_counter()
    plan = O.optimise(P, s, steps, 21.0, False, None, False, 0.0, None, False, tank)
    print(json.dumps({"ok": plan.ok, "message": plan.message, "mb": peak_mb(), "s": time.perf_counter() - t}))
    raise SystemExit

defs = {}
def walk(o):                                           # noqa: E302 - the settings with a range, wherever they stand
    for k, v in (o.items() if isinstance(o, dict) else ()):
        if isinstance(v, dict) and "min" in v and "max" in v:
            defs[k] = v
        walk(v)
walk(O.CFG)                                            # noqa: E305
top = lambda k: float(defs[k]["max"])                  # noqa: E731
three = lambda k: sorted({float(defs[k]["min"]), float(defs[k]["default"]), 60.0, 120.0, top(k)} - {v for v in (60.0, 120.0) if v > top(k)})  # noqa: E731
wide = dict(band=top("soft_band"), hard=max(top("hard_band"), top("soft_band") + 0.05), night=top("night_reduction"),
            floor=float(defs["tank_floor"]["min"]), top=top("tank_target_max"), flow=top("flow_max"))
usual = dict(band=0.5, hard=1.0, night=0.5, floor=40.0, top=53.0, flow=40.0)


def values_mb(sp, n):
    """The most a plan keeps (values.Checkpoints): all, or the limit, or what the milestones and the steps up to the next one need."""
    least = 3 * math.isqrt(n) // 2 + 3
    return min((n + 1) * sp.step_mb(), max(VA.VALUES_MB, least * sp.step_mb()))


def peak(sp, n):
    return values_mb(sp, n) + BASE_MB + WORK_STEPS * sp.step_mb()


t, n, refused, most, worst = time.perf_counter(), 0, 0, 0.0, None
for env in (usual, wide):
    for on, off, hot, hyb in itertools.product(three("min_on"), three("min_off"), (0, *three("tank_min_run")), (None, 0, 60, 240)):
        c = dict(env, on=on, off=off, hot=bool(hot), run=hot or 30, hybrid=hyb is not None, src_on=hyb or 0, src_off=hyb or 0)
        s, steps, tank = case(c, 8)
        sp = SS.StateSpace(P, s, steps, 21.0, tank)
        n += 1
        assert sp.XN == SS.water_nodes(P, s, steps, min(st.tmin for st in steps)), c      # the grid stays (owner, 25 Dec 2026)
        if sp.step_mb() > O.STEP_MB:
            refused += 1
            pl = O.optimise(P, s, steps, 21.0, False, None, False, 0.0, None, False, tank)
            assert not pl.ok and pl.message == O.TOO_MANY, c
            assert env is wide or c["hybrid"] or on > 120 or off > 60 or c["run"] > 60, ("must fit", c, sp.step_mb())
            continue
        mb = peak(sp, STEPS)
        if mb > most:
            most, worst = mb, c
print(f"{n} combinations: at most {most:.0f} MB, {refused} refused ({time.perf_counter() - t:.1f} s)")
assert most <= PEAK_MB, (most, worst)

# real plans, each in a process of its own: a shorter horizon (6 h), the peak within what is worked out for it
N = 24
for name, c in (("the usual settings", dict(usual, on=15, off=15, hot=True, run=30, hybrid=False, src_on=0, src_off=0)),
                ("hot water and long minimum times (#141)", dict(usual, on=120, off=60, hot=True, run=60, hybrid=False, src_on=0, src_off=0)),
                ("the heaviest that fits", worst)):
    s, steps, tank = case(c, N)
    sp = SS.StateSpace(P, s, steps, 21.0, tank)
    r = json.loads(subprocess.run([sys.executable, os.path.abspath(__file__), json.dumps(c), str(N)], capture_output=True, text=True,
                                  check=True).stdout.strip().splitlines()[-1])
    full = r["s"] / N * STEPS
    print(f"{name}: {r['mb']:.0f} MB, {r['s']:.1f} s for 6 h, about {full:.0f} s for 48 h ({sp.NW} water nodes)")
    assert r["message"] != O.TOO_MANY, (name, r)
    assert r["mb"] <= peak(sp, N), (name, r, peak(sp, N))
    assert full < 1800, (name, "too long: the plan process stops after 30 min (plan_process.TIMEOUT_S)", full)
print("plan extremes ok")
