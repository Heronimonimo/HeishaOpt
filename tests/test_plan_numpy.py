"""The planner's numpy backward pass (backward.PlanValues) against the pure-Python reference (options.reference_values,
through options()): the value of every state at every step and the plan made from them, on synthetic cases that reach every
rule of options(): a gas boiler (one at a time, parallel, on/off), an electric room source with its own timers, no
water node, drop levels, tight emitters (the flow limit binds: the search's bisection), a power limit (capped and
zero maximum), a start-up ramp, the heat pump's loop ΔT, unit heaters, the building mass (two passes), steps of
another length than the water table's, price swings, cold and mild weather.

Tolerance: values 1e-9 € (absolute; the values are up to ~€200). Both passes do the same arithmetic in the same
order and came out bit for bit equal here; the margin is for numpy builds whose power or interpolation differ from
Python's in the last bit. Infinite (no feasible action) and NaN (an infinite value times a zero interpolation
weight, which options() then passes over) must agree exactly. The plans (q_set and source heat per step, starts,
cost) must be equal: the reference plan is made from the reference values."""
import importlib, math, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke  # noqa: F401,E402  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
O = importlib.import_module("wpo.plan.optimizer")
SS = importlib.import_module("wpo.plan.state_space")
BW = importlib.import_module("wpo.plan.backward")
OP = importlib.import_module("wpo.plan.options")
M = importlib.import_module("wpo.models.house_model")

VAL_TOL = 1e-9
PLAN_VALUES = O.PlanValues
BW._HeatSearch.STRIDE = 1000             # every heat, as the reference (the quick search: test_plan_reach.py)
BW.REAL = O.np.float64                  # against the pure-Python reference in its own precision; float32: test_plan_memory.py


def params(**kw):
    base = dict(heat_loss=0.23, thermal_mass=25.0, mass_coupling=0.0, internal_heat_gain=1.0, emitter_u=0.104,
                emitter_n=1.4, off_drop=0.0, unit=DefaultUnit(qmin=2.3, qmin_out=0.08, hz_kw0=0.0975, hz_kw1=0.004,
                                                              hz_c=0.49, cop_part=0.2))
    return M.Params(**{**base, **kw})


def steps(prices, t_out=2.0, dt=0.25, **kw):
    out = t_out if isinstance(t_out, list) else [t_out] * len(prices)
    dts = dt if isinstance(dt, list) else [dt] * len(prices)
    ts, rows = 1_800_000_000.0, []
    for k, pr in enumerate(prices):
        extra = {a: (v[k] if isinstance(v, list) else v) for a, v in kw.items()}
        rows.append(O.Step(ts=ts, dt_h=dts[k], price=pr, t_out=out[k], wind=10.0, irr=0.0, tmin=20.5, target=21.0,
                           tmax=21.5, hmin=20.0, hmax=22.0, **extra))
        ts += dts[k] * 3600
    return rows


swing = [0.10 if (k // 8) % 3 == 0 else 0.45 if (k // 8) % 3 == 1 else 0.25 for k in range(48)]
base = dict(flow_max=45, min_on_steps=2, min_off_steps=2)
gas = dict(hybrid=True, gas_eur_kwh=2.0 / (9.77 * 0.95), gas_kwh_m3=9.77, boiler_eff=0.95, boiler_min_kw=7.0,
           boiler_max_kw=20.0, boiler_flow_max=60.0)
airco = dict(hybrid=True, source_room=True, source_elec=True, src_cop7=4.0, src_copm7=2.5, boiler_min_kw=1.0,
             boiler_max_kw=3.0, src_min_on_steps=1, src_min_off_steps=3)
CASES = [
    ("mild, price swings", params(), O.Settings(**base), steps(swing, t_out=9.0), 21.0, False, {}),
    ("cold, price swings, mass", params(mass_coupling=2.7), O.Settings(**base), steps(swing, t_out=-6.0), 20.6, True,
     dict(m0=20.8)),
    ("drop levels", params(off_drop=0.25), O.Settings(**base), steps(swing, t_out=4.0), 21.0, True, dict(d0=-0.1)),
    ("tight emitters", params(emitter_u=0.06), O.Settings(flow_max=33, min_on_steps=2, min_off_steps=1),
     steps(swing, t_out=-3.0), 20.8, True, {}),
    ("low flow limit, long min on (#101)", params(emitter_u=0.177, emitter_n=1.2, water_mass=0.68,
     unit=DefaultUnit(qmin=3.7, qmin_out=0.0, hz_kw0=0.0975, hz_kw1=0.004, hz_c=0.49, cop_part=0.2)),
     O.Settings(flow_max=40, min_on_steps=4, min_off_steps=4), steps(swing, t_out=10.0), 19.2, False, {}),
    ("power limit", params(), O.Settings(**base),
     steps(swing, t_out=-2.0, qmax=[0.0 if 10 <= k < 14 else 3.5 if k % 2 else None for k in range(48)]), 21.0, False, {}),
    ("start-up ramp, loop dT, unit heaters", params(loop_dt=[[2.0, 3.0], [6.0, 5.0]]),
     O.Settings(flow_max=45, min_on_steps=3, min_off_steps=2, ramp=[(0.5, 0.6), (0.8, 0.85)]),
     steps(swing, t_out=1.0, aux_on_kw=0.02, aux_off_kw=[0.01 if k % 5 else 0.0 for k in range(48)]), 21.0, False, {}),
    ("gas boiler, expensive", params(), O.Settings(**base, **gas), steps([1.40] * 32 + swing[:16], t_out=2.0),
     21.0, False, dict(b_on0=True)),
    ("gas boiler parallel, cold", params(), O.Settings(**base, **gas, hybrid_parallel=True),
     steps([0.75] * 48, t_out=-8.0), 20.0, False, {}),
    ("gas boiler on/off, drop", params(off_drop=0.2), O.Settings(**base, **gas, boiler_modulating=False),
     steps([1.0 if k % 12 < 6 else 0.2 for k in range(48)], t_out=-1.0), 20.7, False, {}),
    ("electric room source, own timers", params(), O.Settings(**base, **airco),
     steps(swing, t_out=[-4.0 + k * 0.25 for k in range(48)]), 20.6, True, {}),
    ("heavy floor, resistance to it", params(emitter_u=0.21, emitter_n=1.5, water_mass=5.3, water_resistance=1.0, thermal_mass=6.5,
     mass_coupling=1.5, loop_dt=[[2.0, 3.0], [6.0, 5.0]]), O.Settings(**base), steps(swing, t_out=3.0), 21.0, True, dict(m0=20.9, x0=4.0)),
    ("heavy floor, tight flow, gas boiler, drop", params(emitter_u=0.21, emitter_n=1.5, water_mass=3.0, water_resistance=1.0, off_drop=0.2),
     O.Settings(**{**base, "flow_max": 31}, **gas), steps([1.0 if k % 12 < 6 else 0.2 for k in range(24)], t_out=-4.0), 20.8, False, {}),
    ("mixed step lengths", params(), O.Settings(**base), steps(swing[:40], t_out=3.0, dt=[0.25] * 32 + [0.5] * 8),
     21.0, False, {}),
]


def compare(Vn, Vp):
    diff, mism = 0.0, 0
    for Ak, Bk in zip(Vn, Vp):
        for ra, rb in zip(Ak.tolist(), Bk):
            for a, b in zip(ra, rb):
                if math.isfinite(a) and math.isfinite(b):
                    diff = max(diff, abs(a - b))
                elif not (math.isnan(a) and math.isnan(b)) and a != b:
                    mism += 1
    return diff, mism


def run(name, p, s, st, t0, on0, kw, no_water=False):
    stats = {"diff": 0.0, "mism": 0, "t_np": 0.0, "t_py": 0.0, "states": None}
    ref = []                                           # the reference values per backward pass, for the second plan

    def both(sp, steps_, mnom, V_end, _start=None):
        t = time.perf_counter()
        Vn = PLAN_VALUES(sp, steps_, mnom, V_end)
        stats["t_np"] += time.perf_counter() - t
        t = time.perf_counter()
        Vp = OP.reference_values(sp, steps_, mnom, OP.make_options(sp, OP.value_at(sp)), V_end)
        stats["t_py"] += time.perf_counter() - t
        d, m = compare(Vn, Vp)
        stats["diff"], stats["mism"] = max(stats["diff"], d), stats["mism"] + m
        stats["states"] = (sp.NS, sp.M, sp.MB, sp.ND, sp.NW, sp.G)
        ref.append(Vp)
        return Vn
    wm = SS.water_mass
    if no_water:
        SS.water_mass = lambda p: 0.0
    try:
        O.PlanValues = both
        a = O.optimise(p, s, st, t0, on0, **kw)
        O.PlanValues = lambda *a: ref.pop(0)          # the same passes again: the reference's values
        b = O.optimise(p, s, st, t0, on0, **kw)
    finally:
        O.PlanValues, SS.water_mass = PLAN_VALUES, wm
    assert a.ok and b.ok, (name, a.message, b.message)
    qa, qb = [x["q_set"] for x in a.steps], [x["q_set"] for x in b.steps]
    ba, bb = [x.get("q_boiler") for x in a.steps], [x.get("q_boiler") for x in b.steps]
    print(f"{name:40s} states {stats['states']}: max value diff {stats['diff']:.1e} EUR, inf mismatches {stats['mism']}, "
          f"cost {a.cost:.4f} / {b.cost:.4f}, backward {stats['t_py']:.2f} s -> {stats['t_np']:.2f} s")
    assert stats["diff"] <= VAL_TOL and stats["mism"] == 0, (name, stats)
    assert not ref and qa == qb and ba == bb and a.starts == b.starts and abs(a.cost - b.cost) < 1e-9, (
        name, [(k, x, y) for k, (x, y) in enumerate(zip(qa, qb)) if x != y][:5], a.cost, b.cost)
    return a


plans = {case[0]: run(*case) for case in CASES}
run("no water node", *CASES[0][1:], no_water=True)
# the cases reach what they are meant to
assert any((x["q_boiler"] or 0) > 0 for x in plans["gas boiler, expensive"].steps)
assert any(x["source"] == "both" for x in plans["gas boiler parallel, cold"].steps)
assert any(x["source"] in ("boiler", "both") for x in plans["electric room source, own timers"].steps)
assert any(x["start_ramp"] for x in plans["start-up ramp, loop dT, unit heaters"].steps)
assert any(x["drop"] < 0 for x in plans["drop levels"].steps)
assert any(x["q_set"] > 0 and x["flow"] >= 32.5 for x in plans["tight emitters"].steps)
assert all(x["q_set"] == 0 for x in plans["power limit"].steps[10:14])
# #101: a room below its minimum is heated at once, though 24 K above the room is above Max flow temperature
cold = plans["low flow limit, long min on (#101)"].steps
assert cold[0]["q_set"] > 0 and max(x["flow"] or 0 for x in cold) < 39, [(x["q_set"], x["flow"]) for x in cold[:8]]
p_, s_ = params(emitter_u=0.177, emitter_n=1.2, water_mass=0.68), O.Settings
nodes = {fm: SS.water_nodes(p_, s_(flow_max=fm), steps(swing, t_out=10.0), 22.5) for fm in (25, 30, 40, 45, 60)}
assert nodes[60] == list(SS.WATER_NODES) and 16 < nodes[40][-1] < 18.5 and nodes[25][-1] >= SS.WATER_TOP_MIN, nodes
assert all(a < b for n in nodes.values() for a, b in zip(n, n[1:])), nodes
print("numpy backward pass = pure-Python reference ok")
