"""Hybrid: a gas boiler as a second heat source. Off: the plan as before. On: per step heat pump, boiler, both
(parallel only) or neither; on/off boilers at their maximum; the same minimum on / off times; the water temperature
asked of the boiler; boiler hours left out of the fits; the coordinator's boiler request."""
import asyncio, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T
import importlib
O = importlib.import_module("wpo.plan.optimizer")
SP = importlib.import_module("wpo.plan.step_physics")
M = importlib.import_module("wpo.models.house_model")
from unit_fixture import DefaultUnit  # noqa: E402
F = importlib.import_module("wpo.models.fit")

p = M.Params(heat_loss=0.23, thermal_mass=25.0, mass_coupling=0.0, internal_heat_gain=1.0, emitter_u=0.104, emitter_n=1.4, unit=DefaultUnit(qmin=2.3, qmin_out=0.08, hz_kw0=0.0975, hz_kw1=0.004, hz_c=0.49, cop_part=0.2))


def steps(prices, t_out=2.0):
    return [O.Step(ts=k * 900.0, dt_h=0.25, price=pr, t_out=t_out, wind=10.0, irr=0.0, tmin=20.5, target=21.0, tmax=21.5,
                   hmin=20.0, hmax=22.0) for k, pr in enumerate(prices)]


base = dict(flow_max=45, min_on_steps=2, min_off_steps=2)
hyb = dict(hybrid=True, gas_eur_kwh=2.0 / (9.77 * 0.95), gas_kwh_m3=9.77, boiler_eff=0.95, boiler_min_kw=7.0,
           boiler_max_kw=20.0, boiler_flow_max=60.0)
st0 = steps([0.3])[0]
# the boiler levels: a modulating boiler in steps between its minimum and maximum, an on/off boiler at its maximum
assert SP.boiler_levels(O.Settings(comfort_weight=18, **base, **hyb)) == [0.0, 7.0, 7.0 + 13 / 3, 7.0 + 26 / 3, 20.0]
assert SP.boiler_levels(O.Settings(comfort_weight=18, **base, **hyb, boiler_modulating=False)) == [0.0, 20.0]

# expensive electricity (€1.40) for 12 h at 2 °C: gas (€0.215 per kWh heat) is cheaper than the heat pump (COP ~3.5)
pr = [1.40] * 48
hp = O.optimise(p, O.Settings(comfort_weight=18, **base), steps(pr), 21.0, False)
hy = O.optimise(p, O.Settings(comfort_weight=18, **base, **hyb), steps(pr), 21.0, False)
assert hp.ok and hy.ok and hy.gas_m3 > 0 and hy.cost < hp.cost, (hp.cost, hy.cost, hy.gas_m3)
assert all(x["source"] in ("boiler", "off") for x in hy.steps), {x["source"] for x in hy.steps}
assert hy.cost == sum(x["cost"] for x in hy.steps) or abs(hy.cost - sum(x["cost"] for x in hy.steps)) < 0.01
on = [(x.get("q_boiler") or 0) > 0 for x in hy.steps]
runs, k = [], 0                                       # boiler runs and pauses at least 2 steps (as the heat pump)
while k < len(on):
    j = k
    while j < len(on) and on[j] == on[k]:
        j += 1
    runs.append((on[k], j - k, j == len(on), k == 0))
    k = j
assert all(n >= 2 for v, n, last, first in runs if not last and not (first and not v)), runs
for x in hy.steps:
    if x["q_boiler"] > 0:
        assert 20.0 <= x["boiler_flow"] <= 60.0 and abs(x["gas_m3"] - x["q_boiler"] * 0.25 / (9.77 * 0.95)) < 1e-3, x
# cheap electricity: the heat pump only
cheap = O.optimise(p, O.Settings(comfort_weight=18, **base, **hyb), steps([0.20] * 48), 21.0, False)
assert cheap.ok and cheap.gas_m3 == 0 and any(x["source"] == "heat pump" for x in cheap.steps)
# an on/off boiler only at its maximum
oo = O.optimise(p, O.Settings(comfort_weight=18, **base, **hyb, boiler_modulating=False), steps(pr), 21.0, False)
assert oo.ok and all(x["q_boiler"] in (0.0, 20.0) for x in oo.steps)
# parallel: both may run together when it pays (cold, price in between)
par = O.optimise(p, O.Settings(comfort_weight=18, **base, **hyb, hybrid_parallel=True), steps([0.75] * 48, t_out=-8.0), 20.0, False)
one = O.optimise(p, O.Settings(comfort_weight=18, **base, **hyb), steps([0.75] * 48, t_out=-8.0), 20.0, False)
assert par.ok and one.ok and all(x["source"] != "both" for x in one.steps)
print(f"hybrid plans: 12 h at €1.40: heat pump €{hp.cost:.2f}, hybrid €{hy.cost:.2f} ({hy.gas_m3:.2f} m³); "
      f"−8 °C at €0.75: parallel €{par.cost:.2f} ({sum(1 for x in par.steps if x['source'] == 'both')} steps both), one at a time €{one.cost:.2f}")

# boiler hours left out of the fits (the boiler's heat is not measured)
rows = [{"ts": k * 3600, "q": 3.0, "boiler": 7.0 if k in (3, 4) else 0.0} for k in range(8)] + [{"ts": 99, "q": 2.0}]
assert F.drop_boiler_hours(rows) == 2 and rows[3]["q"] is None and rows[2]["q"] == 3.0 and rows[-1]["q"] == 2.0


# coordinator: the boiler request of the current step, off without hybrid
async def main():
    hass, c = T.setup(T.fc)
    c.live.update_target()
    await c.planner.async_replan()
    assert c.planner.boiler_now() is None
    c.settings.update(hybrid=True, hybrid_gas_price=0.10)          # gas nearly free: the boiler heats
    await c.planner.async_replan()
    c.planner._prev_steps = []        # else, in the last minute of a quarter, the step of the plan without it still applies
    b = c.planner.boiler_now()
    assert c.planner.plan.ok and b is not None and "q_boiler" in c.planner.plan.steps[0], (
        c.planner.plan.message, b, sorted(c.planner.plan.steps[0]), c.settings.get("hybrid"), getattr(c.planner.opt_settings(), "hybrid", None),
        sorted({x.get("source") for x in c.planner.plan.steps}), c.plan_message)
    assert any((x.get("q_boiler") or 0) > 0 for x in c.planner.plan.steps), [x.get("source") for x in c.planner.plan.steps[:8]]
    print("coordinator boiler now:", b, "| sources in the plan:", sorted({x["source"] for x in c.planner.plan.steps}))
    print("hybrid tests ok")


asyncio.run(main())

# the source Boiler active: hours with the boiler really on (also unplanned, its own thermostat) leave the fits
rows = [{"ts": k * 3600, "q": 3.0, "boiler": None, "bact": (1.0 if k in (2, 5) else 0.0)} for k in range(8)]
assert F.drop_boiler_hours(rows) == 2 and rows[2]["q"] is None and rows[5]["q"] is None and rows[3]["q"] == 3.0
# a rejected house fit says why: a house kept warm by another source (heat only in a few hours)
hrs = []
for k in range(24 * 40):
    hrs.append({"ts": 1_700_000_000 + k * 3600, "room": 21.0 + 0.05 * ((k * 7) % 5 - 2), "out": 5.0 + 3 * ((k // 24) % 3),
                "q": 3.0 if k % 10 == 0 else 0.0, "wind": 10.0, "irr": 0.0})
res = F.FitResult()
msgs = []
F._fit_house(hrs, M.Params(), res, msgs)
print("rejected house fit:", msgs[-1][:300])
assert "heat_loss" not in res.params, res.params
assert any("no physical solution" in m or "too little" in m for m in msgs) and res.house_diag.get("hours_with_heat") is not None
assert "another heat source" in res.house_diag.get("hint", ""), res.house_diag
print("boiler active and house diagnostics ok")
