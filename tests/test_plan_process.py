"""The plan in a Python process of its own (plan/plan_process.py): the same plan as here, with a unit map (its pump's
electricity comes from the coordinator), glycol and a tank; a child that fails: the thread, and no further child; stopped
while it runs: no plan and no fallback; nothing of Home Assistant and no secret goes into the child; of the unit map only
the part these steps read, with the same numbers."""
import importlib, math, os, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as S  # noqa: E402,F401  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
import array
O = importlib.import_module("wpo.plan.optimizer")
M = importlib.import_module("wpo.models.house_model")
PP = importlib.import_module("wpo.plan.plan_process")
PH = importlib.import_module("wpo.models.physics")
MF = importlib.import_module("wpo.models.map_file")

ax = {"rh": [40, 60, 100], "lpm": [5.0, 8.0, 20.0], "air": [-20.0, -10.0, 0.0, 10.0, 20.0], "ret": [20.0, 40.0, 60.0], "hz": [20.0, 40.0, 60.0, 80.0]}
v = array.array("d")
for _rh in ax["rh"]:
    for lp in ax["lpm"]:
        for a in ax["air"]:
            for r in ax["ret"]:
                for hz in ax["hz"]:
                    q = 0.09 * hz * (1 + 0.012 * a)
                    v.extend((q, q / (4.6 + 0.07 * a - 0.05 * (r - 30) + 0.01 * lp - 0.008 * hz)))


class Coord:                                           # like the coordinator: cannot go to another process
    lock = threading.Lock()

    def pump_kw_at(self, lpm):
        return 0.0 if lpm <= 0.5 else 0.01 + 0.0001 * lpm ** 2


unit = MF.MapUnit({"order": list(ax), "axes": ax}, v, lpm=12.0, pump_kw=Coord().pump_kw_at)
base = dict(heat_loss=0.2, thermal_mass=20.0, mass_coupling=0.0, internal_heat_gain=0.5, emitter_u=0.2, emitter_n=1.2, off_drop=0.1)
steps = [O.Step(ts=1_800_000_000.0 + k * 900, dt_h=0.25, price=0.25 + 0.1 * math.sin(k / 5), t_out=1.0 + 5.0 * math.sin(k / 6),
                rh=(None, 65.0, 95.0)[k % 3], hz_lim=70.0, p_limit=(None, 1.0)[k // 12], wind=5.0, irr=0.0, tmin=20.5, target=21.0, tmax=21.5, hmin=20.0, hmax=22.0) for k in range(24)]
tank = O.TankIn(**{f: getattr(importlib.import_module("wpo.plan.tank_plan").tank_input(
    importlib.import_module("wpo.models.tank_model").TankModel(ok=True, loss_k=0.15, use_h=[0.2] * 24, capacity=0.25,
        run_bands=[], run_all={"t_out": None, "heat_kw": 3.0, "elec_kw": 1.1, "cop": None, "hz": 40.0, "length_h": 1.0, "runs": 5},
        runs=5, days=9), steps, M.Params(**base, unit=unit), floor=40.0, target=48.0, min_run_min=30, t0=42.0), f)
    for f in O.TankIn.__dataclass_fields__ if O.TankIn.__dataclass_fields__[f].init})


def child():
    pr = PP.PlanProcess()
    pr.off = None                                      # the stand-in HA switches it off for the other tests
    return pr


args = (steps, 20.8, False, None, False, 0.0, None, False)
for name, u, flows, liquid in (("unit map, pump flows, glycol", unit, ((9.0, 0.02), (15.0, 0.05)), 0.93), ("formula unit", DefaultUnit(), (), 1.0)):
    PH.set_liquid(liquid)
    p, s = M.Params(**base, unit=u), O.Settings(flow_max=45, pump_flows=flows)
    here = O.optimise(p, s, *args, tank)
    pr = child()
    t = time.perf_counter()
    there = pr.run(p, O.Settings(flow_max=45, pump_flows=flows), *args, tank)
    assert pr.off is None, pr.off
    assert here.ok and there.steps == here.steps and there.cost == here.cost and there.tank_runs == here.tank_runs, name
    assert any(r["q_limit"] for r in there.steps), name                                # the power limit counts in it
    assert type(there) is O.Plan and u is p.unit
    if u is unit:                                      # only the part of the map these steps look up goes to the child
        sent = PP._portable(p, s, steps).unit
        assert len(sent.v) < 0.7 * len(unit.v), (len(sent.v), len(unit.v))
        assert PP._portable(p, s, []) is p             # no steps: the plan says so itself
    print(f"{name}: the same plan from the child ({time.perf_counter() - t:.2f} s) ok")
PH.set_liquid(1.0)
part = PP._portable(M.Params(**base, unit=unit), O.Settings(), steps).unit
assert [*map(list, (part.rh, part.lpm_ax, part.air))] == [[60, 100], [8, 20], [-10, 0, 10]] and len(part.v) * 15 == len(unit.v) * 4

# a flow the child has no pump electricity for (or any other failure in it): the thread's plan, and no second child
boot, PP._BOOT = PP._BOOT, "raise SystemExit('no such thing')"
pr = child()
assert pr.run(p, s, *args, tank).steps == here.steps and "no such thing" in pr.off, pr.off
PP._BOOT = boot
exe, sys.executable = sys.executable, os.path.join(HERE, "no_python_here")
assert pr.run(p, s, *args, tank).ok                    # no try with the wrong executable: switched off
pr = child()
assert pr.run(p, s, *args, tank).steps == here.steps and pr.off, pr.off
sys.executable = exe
print("a child that fails or cannot start: calculated here ok")

# a child the system killed, or out of memory (#141): no plan inside Home Assistant, and the next plan tries a child again
class Gone:
    def __init__(self, code, err):
        self.returncode, self.err = code, err

    def communicate(self, data=None, timeout=None):
        return b"", self.err

    def kill(self):
        pass


popen, opt = PP.subprocess.Popen, PP.optimise
for code, text in ((-9, b""), (1, b"Traceback ...\nMemoryError: Unable to allocate 9 MiB")):
    PP.subprocess.Popen = lambda *a, code=code, text=text, **k: Gone(code, text)
    PP.optimise = lambda *a: (_ for _ in ()).throw(AssertionError("planned inside Home Assistant"))
    pr = child()
    try:
        pr.run(p, s, *args, tank)
        raise SystemExit("a killed child must give no plan")
    except RuntimeError as err:
        assert "too little free memory" in str(err), err
    finally:
        PP.subprocess.Popen, PP.optimise = popen, opt
    assert pr.off is None and pr.run(p, s, *args, tank).steps == here.steps
print("a child killed for lack of memory: no plan in Home Assistant, the next one tries again ok")

# HeishaOpt unloads while the child runs: stopped at once, no plan
PP._BOOT = "import time; time.sleep(60)"
pr = child()
threading.Timer(1.0, pr.stop).start()
t = time.perf_counter()
pl = pr.run(p, s, *args, tank)
assert not pl.ok and "stopping" in pl.message and time.perf_counter() - t < 20, pl.message
print("stopped while it runs ok")

# the child has no Home Assistant (looked at when it is done) and no secrets
os.environ["SUPERVISOR_TOKEN"] = "x"
PP._BOOT = "import os, sys; assert 'SUPERVISOR_TOKEN' not in os.environ\n" \
    "os._exit = lambda _code: sys.exit([m for m in sys.modules if m.startswith('homeassistant')] or 0)\n" + boot
pr = child()
assert pr.run(p, s, *args, tank).steps == here.steps and pr.off is None, pr.off
PP._BOOT = boot
print("plan process tests ok")
