"""The plan's backward pass (values.PlanValues) against the slow and simple reference (plan_reference.py): the values of
every step, on synthetic cases that reach every rule of options.py: a gas boiler (one at a time, parallel, on/off), an
electric room source with its own timers, no water node, drop levels, tight emitters (the flow limit binds: the highest
possible heat), a power limit (capped and zero maximum), a start-up ramp, the heat pump's loop ΔT, unit heaters, the
building mass (two passes), steps of another length than the water table's, price swings, cold and mild weather.

Tolerance: 1e-9 € (absolute; the values are up to ~€200), in the reference's precision and with every heat tried (the real
precision: test_plan_memory.py; the quick search for the best heat: test_plan_reach.py). An impossible state must be
impossible in both. `python tests/test_plan_numpy.py 1/4`: the first of four parts, to run them side by side."""
import importlib, math, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke  # noqa: F401,E402  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
O = importlib.import_module("wpo.plan.optimizer")
SS = importlib.import_module("wpo.plan.state_space")
R = importlib.import_module("plan_reference")
M = importlib.import_module("wpo.models.house_model")

VAL_TOL = 1e-9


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
style = dict(comfort_weight=18)                    # Balanced; without it only the limits count
gas = dict(hybrid=True, gas_eur_kwh=2.0 / (9.77 * 0.95), gas_kwh_m3=9.77, boiler_eff=0.95, boiler_min_kw=7.0,
           boiler_max_kw=20.0, boiler_flow_max=60.0)
airco = dict(hybrid=True, source_room=True, source_elec=True, src_cop7=4.0, src_copm7=2.5, boiler_min_kw=1.0,
             boiler_max_kw=3.0, src_min_on_steps=1, src_min_off_steps=3)
heater = dict(hybrid=True, hybrid_parallel=True, source_heater=True, source_elec=True, boiler_modulating=False,
              boiler_min_kw=3.0, boiler_max_kw=3.0, boiler_flow_max=45, src_min_on_steps=4, src_min_off_steps=1)
CASES = [
    ("mild, price swings", params(), O.Settings(**base), steps(swing, t_out=9.0), 21.0, False, {}),
    ("cold, price swings, mass", params(mass_coupling=2.7), O.Settings(**base, **style), steps(swing, t_out=-6.0), 20.6, True,
     dict(m0=20.8)),
    ("drop levels", params(off_drop=0.25), O.Settings(**base, **style), steps(swing, t_out=4.0), 21.0, True, dict(d0=-0.1)),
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
    ("backup heater, cold, a power limit in some steps", params(), O.Settings(**base, **heater),
     steps(swing, t_out=-8.0, qmax=5.0, qmax_heater=4.6, p_limit=[3.0 if k % 16 < 5 else None for k in range(48)]), 20.6, True, {}),
    ("gas boiler parallel, cold", params(), O.Settings(**base, **gas, hybrid_parallel=True),
     steps([0.75] * 48, t_out=-8.0), 20.0, False, {}),
    ("gas boiler on/off, drop", params(off_drop=0.2), O.Settings(**base, **gas, boiler_modulating=False),
     steps([1.0 if k % 12 < 6 else 0.2 for k in range(48)], t_out=-1.0), 20.7, False, {}),
    ("electric room source, own timers", params(), O.Settings(**base, **airco),
     steps(swing, t_out=[-4.0 + k * 0.25 for k in range(48)]), 20.6, True, {}),
    ("heavy floor, resistance to it", params(emitter_u=0.21, emitter_n=1.5, water_mass=5.3, water_resistance=1.0, thermal_mass=6.5,
     mass_coupling=1.5, loop_dt=[[2.0, 3.0], [6.0, 5.0]]), O.Settings(**base), steps(swing, t_out=3.0), 21.0, True, dict(m0=20.9, x0=4.0)),
    ("heavy floor, tight flow, gas boiler, drop", params(emitter_u=0.21, emitter_n=1.5, water_mass=3.0, water_resistance=1.0, off_drop=0.2),
     O.Settings(**{**base, "flow_max": 31}, **gas, **style), steps([1.0 if k % 12 < 6 else 0.2 for k in range(24)], t_out=-4.0), 20.8, False, {}),
    ("mixed step lengths", params(), O.Settings(**base), steps(swing[:40], t_out=3.0, dt=[0.25] * 32 + [0.5] * 8),
     21.0, False, {}),
]


def run(name, p, s, st, t0, on0, kw, no_water=False):
    checked, began, water_mass = R.Checked(O), time.perf_counter(), SS.water_mass
    if no_water:
        SS.water_mass = lambda p: 0.0
    try:
        a = checked.plan(p, s, st, t0, on0, **kw)
    finally:
        SS.water_mass = water_mass
    assert a.ok, (name, a.message)
    print(f"{name:40s} {checked.sp.NS} states: max value diff {checked.diff:.1e} EUR, {checked.only_one} possible in only one, "
          f"cost {a.cost:.4f}, {time.perf_counter() - began:.0f} s", flush=True)
    assert checked.diff <= VAL_TOL and checked.only_one == 0, name
    return a


part, parts = map(int, sys.argv[1].split("/")) if len(sys.argv) > 1 else (1, 1)
plans = {case[0]: run(*case) for case in CASES[part - 1::parts]}
if part == parts:
    run("no water node", *CASES[0][1:], no_water=True)


def check(name, right):
    """The case reaches what it is meant to."""
    assert name not in plans or right(plans[name].steps), name


check("gas boiler, expensive", lambda rows: any((x["q_boiler"] or 0) > 0 for x in rows))
check("gas boiler parallel, cold", lambda rows: any(x["source"] == "both" for x in rows))
check("electric room source, own timers", lambda rows: any(x["source"] in ("boiler", "both") for x in rows))
check("start-up ramp, loop dT, unit heaters", lambda rows: any(x["start_ramp"] for x in rows))
check("drop levels", lambda rows: any(x["drop"] < 0 for x in rows))
check("tight emitters", lambda rows: any(x["q_set"] > 0 and x["flow"] >= 32.5 for x in rows))
check("power limit", lambda rows: all(x["q_set"] == 0 for x in rows[10:14]))
# #101: a room below its minimum is heated at once, though 24 K above the room is above Max flow temperature
check("low flow limit, long min on (#101)", lambda rows: rows[0]["q_set"] > 0 and max(x["flow"] or 0 for x in rows) < 39)
# the water at its maximum within the minimum on time: the heat pump stops by itself, and the values know it (one real house's
# plan ran into it at 10.34 € for a day that can cost 4.79 €)
check("heavy floor, tight flow, gas boiler, drop", lambda rows: min(x["t_room"] for x in rows) > 20.5)
p_, s_ = params(emitter_u=0.177, emitter_n=1.2, water_mass=0.68), O.Settings
nodes = {fm: SS.water_nodes(p_, s_(flow_max=fm), steps(swing, t_out=10.0), 22.5) for fm in (25, 30, 40, 45, 60)}
assert nodes[60] == list(SS.WATER_NODES) and 16 < nodes[40][-1] < 18.5 and nodes[25][-1] >= SS.WATER_TOP_MIN, nodes
assert all(a < b for n in nodes.values() for a, b in zip(n, n[1:])), nodes
print("numpy backward pass = pure-Python reference ok")
