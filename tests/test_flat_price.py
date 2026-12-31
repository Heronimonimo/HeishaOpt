"""The plan with a flat price (a fixed tariff): the cost is then the electricity, so the plan must still use the COP
differences and the thermal mass, and must not fall into degenerate plans.
1. A mild afternoon and a cold night, a very flexible comfort style: the plan heats more in the warm hours (higher COP) than in
   the cold ones, though the house loses more heat in the cold: the room rises through the afternoon and the house's
   mass carries it through the night; less electricity than a plain thermostat and than the same day held firmly at the target.
2. Ties: at minimum load on a cold night, a stop of one step and a restart looked a little cheaper in the model (the
   cooled water restarts at a lower flow); the start tie-breaker (plan.start_tie_kwh) keeps it running: fewer starts
   for almost the same electricity."""
import dataclasses as dc
import importlib
import math
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub  # noqa: E402

ha_stub.install()
pkg = types.ModuleType("wpo")
pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]
sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only fitted models)
M = importlib.import_module("wpo.models.house_model")
O = importlib.import_module("wpo.plan.optimizer")
OP = importlib.import_module("wpo.plan.options")
BW = importlib.import_module("wpo.plan.backward")

PRICE = 0.30                                         # € / kWh, the same in every step
s = O.Settings(comfort_weight=1, min_on_steps=2, min_off_steps=1)            # very flexible

# ---------------------------------------------------------------- 1. COP and thermal mass with a flat price
p = M.Params(heat_loss=0.25, heat_loss_wind=0.0, thermal_mass=30.0, sun_heat_gain=0.0, sun_heat_gain_slow=0.0, internal_heat_gain=1.2,
             emitter_u=0.12, emitter_n=1.3,
             unit=DefaultUnit(cop_part=0.112, hz_kw0=0.1097, hz_kw1=0.0048, qmin=1.3, qmin_out=0.04))


def t_out(k):                                        # −3 °C at 03:00 … +7 °C at 15:00 (step 0 = midnight)
    return 2 + 5 * math.cos(((k * 0.25) % 24 - 15) / 24 * 2 * math.pi)


def day():
    return [O.Step(ts=k * 900.0, dt_h=0.25, price=PRICE, t_out=t_out(k), wind=0.0, irr=0.0, tmin=20.0,
                   target=21.0, tmax=22.0, qmax=5.9, qmax_off=4.2)
            for k in range(96)]


wide = O.optimise(p, s, day(), 21.0, True)
assert wide.ok, wide.message
q = [x["q_set"] for x in wide.steps]
room = [x["t_room"] for x in wide.steps]
mean = lambda a, b: sum(q[a * 4:b * 4]) / ((b - a) * 4)   # noqa: E731
q_cold, q_warm = mean(0, 6), mean(11, 18)
base_kwh = wide.baseline_cost / PRICE
print(f"flat price, flexible: heat {q_cold:.2f} kW at night (−3 °C), {q_warm:.2f} kW in the afternoon (+7 °C); "
      f"room {room[9 * 4]:.2f} at 09:00 → {room[20 * 4]:.2f} at 20:00; {wide.energy_el:.2f} kWh "
      f"(plain thermostat {base_kwh:.2f}), {wide.starts} starts")
assert q_warm > q_cold + 1.0, (q_cold, q_warm)                    # heat moved into the warm hours
assert room[20 * 4] - room[9 * 4] > 0.3, (room[9 * 4], room[20 * 4])   # the house stores it
assert min(room) > 20.0, min(room)                                # above the lowest room temperature
assert wide.energy_el < 0.97 * base_kwh, (wide.energy_el, base_kwh)
assert wide.starts <= 2, wide.starts                              # no on/off pattern
narrow = O.optimise(p, dc.replace(s, comfort_weight=54), day(), 21.0, True)
qn = [x["q_set"] for x in narrow.steps]
print(f"comfort: {narrow.energy_el:.2f} kWh, night heat {sum(qn[:24]) / 24:.2f} kW")
assert narrow.ok and wide.energy_el < 0.97 * narrow.energy_el, (wide.energy_el, narrow.energy_el)
assert sum(qn[:24]) / 24 > q_cold + 0.5                           # a firm style leaves less room to shift
print("flat price: COP and thermal mass used")

# ---------------------------------------------------------------- 2. ties: fewer starts
p2 = M.Params(heat_loss=0.22541, heat_loss_wind=0.00195, thermal_mass=36.83, sun_heat_gain=0.03472, sun_heat_gain_slow=-0.03605,
              internal_heat_gain=1.2325 + 0.309, emitter_u=0.10342, emitter_n=1.4,
              unit=DefaultUnit(cop_part=0.112, hz_kw0=0.1097, hz_kw1=0.0048, qmin=2.247, qmin_out=0.0806))
night = [O.Step(ts=k * 900.0, dt_h=0.25, price=PRICE, t_out=4 + 4 * math.cos(((k * 0.25) - 15) / 24 * 2 * math.pi),
                wind=3.0, irr=0.0, tmin=20.6, hmin=20.3, target=20.9, tmax=21.6, hmax=22.0, qmax=5.9, qmax_off=4.2)
         for k in range(96)]
with_tie = O.optimise(p2, s, night, 20.9, False)
saved = OP.START_TIE_KWH
OP.START_TIE_KWH = BW.START_TIE_KWH = 0.0
try:
    no_tie = O.optimise(p2, s, night, 20.9, False)
finally:
    OP.START_TIE_KWH = BW.START_TIE_KWH = saved
print(f"minimum load, flat price: {with_tie.starts} starts, {with_tie.energy_el:.3f} kWh with the start tie-breaker; "
      f"{no_tie.starts} starts, {no_tie.energy_el:.3f} kWh without")
assert with_tie.ok and no_tie.ok
assert with_tie.starts < no_tie.starts, (with_tie.starts, no_tie.starts)
pattern = "".join("o" if x["q_set"] > 0 else "." for x in with_tie.steps)
# at most two stops and restarts in the first 20 h (the end: terminal). None with water nodes 5 K apart; two with those of
# 24 Dec 2026, for 3 % less electricity with one start more, as with nodes every 0.25 K
assert pattern[:80].count(".o") <= 2, pattern


def net(plan):                                       # kWh, less what the heat left in the house at the end is worth
    cop = sum(x["q_set"] for x in plan.steps) * 0.25 / plan.energy_el
    return plan.energy_el - p2.thermal_mass * (plan.steps[-1]["t_room"] - 20.9) / cop


print(f"with the heat left in the house: {net(with_tie):.3f} kWh with, {net(no_tie):.3f} without; room at the end "
      f"{with_tie.steps[-1]['t_room']:.2f} and {no_tie.steps[-1]['t_room']:.2f}")
# (2.1 % for 3 starts instead of 13 since a change of the heat costs 5 % in the choice, 1.8 % with 10 %: the plan with the
# tie-breaker stayed the same, the one without got a little cheaper)
assert net(with_tie) < 1.025 * net(no_tie), (net(with_tie), net(no_tie))
print("flat price tests ok")
