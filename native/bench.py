"""bench.py: wouxy's case (#109), 48 h: the plan with numpy alone and with the compiled loops, full and coarse-then-fine."""
import contextlib, importlib, io, math, os, resource, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
if len(sys.argv) == 1:
    for lib in ("", os.path.join(HERE, "kernels.so")):
        for how in ("full", "refine", "off"):
            subprocess.run([sys.executable, __file__, how], env={**os.environ, "HEISHAOPT_NATIVE": lib}, check=True)
    sys.exit()
os.chdir(HERE + "/../tests"); sys.path.insert(0, ".")
with contextlib.redirect_stdout(io.StringIO()):
    import test_coordinator_smoke  # noqa: F401
from unit_fixture import DefaultUnit
I = importlib.import_module
O, M, T, V = I("wpo.plan.optimizer"), I("wpo.models.house_model"), I("wpo.plan.tank_plan"), I("wpo.plan.values")
TM = I("wpo.models.tank_model").TankModel
p = M.Params(heat_loss=.15, thermal_mass=15., internal_heat_gain=.4, emitter_u=.35, emitter_n=1.1, off_drop=.2, water_mass=.35, water_resistance=1.35, unit=DefaultUnit())
st = [O.Step(ts=1.8e9 + j * 900, dt_h=.25, price=.25 + .1 * math.sin(j / 9), t_out=3., wind=5., irr=0., tmin=20.7, target=21., tmax=21.3, hmin=20.5, hmax=21.5) for j in range(192)]
s = O.Settings(flow_max=40, min_on_steps=6, min_off_steps=3)
def tank():
    if sys.argv[1] == "off": return None
    return T.tank_input(TM(ok=True, loss_k=.15, use_h=[.2] * 24, capacity=.25, run_bands=[], run_all={"t_out": None, "heat_kw": 3., "elec_kw": 1.1, "cop": None, "hz": 40., "length_h": 1., "runs": 5}, runs=5, days=9), st, p, floor=40., target=48., top=53., min_run_min=30, t0=44.)
def put(d):
    for name, v in d.items():
        for k, m in list(sys.modules.items()):
            if k.startswith("wpo.plan") and hasattr(m, name): setattr(m, name, v)
got, pf, PV = {}, O.plan_from, V.PlanValues
def cap(sp, ch): got.update(sp=sp, ch=ch); return pf(sp, ch)
O.plan_from = cap
def one():
    r = O.optimise(p, s, st, 21., False, None, False, 0., None, False, tank()); assert r.ok, r.message; return r
if len(sys.argv) > 2:
    import cProfile, pstats
    q = cProfile.Profile(); q.runcall(one); pstats.Stats(q).sort_stats("tottime").print_stats(22); sys.exit()
t = time.process_time()
if sys.argv[1] == "refine":
    fine = {k: getattr(I("wpo.plan." + m), k) for k, m in dict(NODE_K="tank_plan", GRID_STEP="state_space", DROP_LEVELS="state_space", WATER_NODES="state_space").items()}
    put(dict(GRID_STEP=.1, NODE_K=4., DROP_LEVELS=2, WATER_NODES=[0, 3, 6, 9, 13, 24])); one(); put(fine)
    PV.SMEAR, PV.ROOM_K, PV.WATER_K, PV.TANK_K = 8, .3, 2., 2.
    path = [O.start_state(got["sp"], st[0], 21., None, 0., False, False, None)] + [c.option.after for c in got["ch"]]
    O.PlanValues = lambda *a: PV(*a, path=path)
r = one()
print(f"{'compiled' if os.environ.get('HEISHAOPT_NATIVE') else 'numpy   '} {sys.argv[1]:6s} {time.process_time() - t:6.2f} s  cost {r.cost:.4f}  "
      f"runs {r.starts}/{r.tank_runs}  peak {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB", flush=True)
