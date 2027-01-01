"""The backup heater as the plan's second heat source (*Steer the backup heater*): electric, 1 kWh of heat per kWh, only
next to the heat pump heating the house. Used when its heat is worth its price: with the heat pump too small for the
house, in the cheapest hours, and at prices below zero; never over a step's power limit, nor in hot-water runs."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke  # noqa: F401,E402  (stand-in HA, the package as "wpo")
from unit_fixture import DefaultUnit  # noqa: E402
O = importlib.import_module("wpo.plan.optimizer")
M = importlib.import_module("wpo.models.house_model")

p = M.Params(heat_loss=0.23, thermal_mass=25.0, mass_coupling=0.0, internal_heat_gain=1.0, emitter_u=0.104, emitter_n=1.4,
             unit=DefaultUnit(qmin=2.3, qmin_out=0.08, hz_kw0=0.0975, hz_kw1=0.004, hz_c=0.49, cop_part=0.2))
DAY = [.24, .23, .22, .22, .23, .25, .30, .38, .40, .34, .29, .26, .25, .25, .27, .31, .38, .46, .48, .42, .36, .31, .28, .26]
PRICES = [x for x in DAY * 2 for _ in range(4)]
BASE = dict(flow_max=45, min_on_steps=2, min_off_steps=2, comfort_weight=18)
HEATER = dict(hybrid=True, hybrid_parallel=True, source_heater=True, source_elec=True, boiler_modulating=False,
              boiler_min_kw=3.0, boiler_max_kw=3.0, boiler_flow_max=45, src_min_on_steps=4, src_min_off_steps=1)


def plan(t_out, qmax, heater=True, prices=PRICES, limit=None, source_on=0):
    steps = [O.Step(ts=k * 900.0, dt_h=0.25, price=x, t_out=t_out, wind=10.0, irr=0.0, tmin=19.0, target=21.0, tmax=23.0,
                    hmin=19.0, hmax=23.0, qmax=qmax, p_limit=limit) for k, x in enumerate(prices)]
    found = O.optimise(p, O.Settings(**BASE, **(HEATER if heater else {})), steps, 21.0, True, None, source_on)
    assert found.ok
    return found


on = lambda found: [x.get("q_heater", 0) > 0 for x in found.steps]
low = lambda found: min(x["t_room"] for x in found.steps)

# mild weather: never, and the same plan as without it
mild, without = plan(2, 6.0), plan(2, 6.0, heater=False)
assert not any(on(mild)) and abs(mild.cost - without.cost) < 1e-6

# the heat pump 1 kW short: in the cheaper hours, at least an hour at a time, next to the heat pump; the room stays warmer
short, without = plan(-7, 5.2), plan(-7, 5.2, heater=False)
used = on(short)
assert low(without) < 20.0 and low(short) > 20.5, (low(without), low(short))
mean = lambda v: sum(v) / len(v)
assert mean([x for x, u in zip(PRICES, used) if u]) < mean([x for x, u in zip(PRICES, used) if not u]) - 0.05
assert all(x["q"] > 0 and x["q_heater"] == 3.0 for x, u in zip(short.steps, used) if u)
runs = "".join("1" if u else "0" for u in used).split("0")
assert all(len(r) >= 4 for r in runs[:-1] if r), runs
assert abs(short.cost - sum(x["cost"] for x in short.steps)) < 0.01

# the water is warmer then: at its current limit the heat pump makes less heat, and the plan counts on that
SL = importlib.import_module("wpo.plan.step_limits")
steps = [O.Step(ts=0.0, dt_h=0.25, price=0.3, t_out=-10.0, wind=10.0, irr=0.0, tmin=19.0, target=21.0, tmax=23.0, hz_lim=60.0)]
FU = importlib.import_module("wpo.models.fitted_unit"); CAT = importlib.import_module("wpo.models.catalogue")
real = M.Params(**{**p.__dict__, "unit": FU.FittedUnit(next(e for e in CAT.models() if e["code"] == "MDC05J3E5")).with_flow(13.0)})
step = SL.with_limits(real, O.Settings(**BASE, **HEATER), steps)[0]
assert 0.85 * step.qmax < step.qmax_heater < step.qmax, (step.qmax, step.qmax_heater)
assert SL.with_limits(real, O.Settings(**BASE), steps)[0].qmax_heater is None

# a power limit both don't fit under: never; one they fit under: as without a limit
assert not any(on(plan(-7, 5.2, limit=3.5))) and any(on(plan(-7, 5.2, limit=9.0)))

# prices below zero: its heat earns money, also in mild weather
free = list(PRICES); free[44:60] = [-0.05] * 16
assert any(on(plan(2, 6.0, prices=free))[44:60]) and not any(on(plan(2, 6.0, prices=free))[:40])

# one quarter on already: it stays on for the rest of its hour; long on: it may stop
assert on(plan(2, 6.0, source_on=1))[:4] == [True, True, True, False] and not on(plan(2, 6.0, source_on=1000))[0]
print("backup heater in the plan ok")
