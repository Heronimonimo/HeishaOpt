"""0.28: the hybrid's second heat source generalised: an electric element in the water (each step's price ÷ COP 1), an
airco in the room (price ÷ its COP, alongside the heat pump, no water temperature), a pellet stove in the room (fuel,
its own minimum on / off time). The gas boiler stays as it was (test_hybrid.py)."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_hybrid as H                      # the same house, table and step helper (runs the boiler tests too)
O, SP, p = H.O, H.SP, H.p

# the COP of an electric source: linear through −7 and +7 °C, never below 1
s = O.Settings(hybrid=True, source_elec=True, src_cop7=4.0, src_copm7=2.5)
assert abs(SP.src_cop_at(s, 7.0) - 4.0) < 1e-9 and abs(SP.src_cop_at(s, -7.0) - 2.5) < 1e-9
assert abs(SP.src_cop_at(s, 0.0) - 3.25) < 1e-9 and SP.src_cop_at(O.Settings(src_cop7=1.0, src_copm7=1.0), -20) == 1.0
st = H.steps([0.40])[0]
assert abs(SP.src_eur_kwh(s, st) - 0.40 / SP.src_cop_at(s, st.t_out)) < 1e-12
assert SP.src_eur_kwh(O.Settings(hybrid=True, gas_eur_kwh=0.2), st) == 0.2

base = dict(H.base)
p = H.M.Params(**{**p.as_dict(), "emitter_u": 0.25})              # big radiators: the heat pump's output is the limit
cold = H.steps([0.30] * 48, t_out=-15.0)                         # the heat pump alone falls short: the room drops
# (with the test house's own radiators the water temperature is the limit at −12 °C: a source in the water cannot
# add heat there, only a room source can)

# an electric element in the water: never cheaper than the heat pump, used only to make up the shortfall
el = dict(hybrid=True, hybrid_parallel=True, source_elec=True, src_cop7=1.0, src_copm7=1.0, boiler_min_kw=3.0,
          boiler_max_kw=3.0, boiler_flow_max=55.0, boiler_modulating=False)
hp = O.optimise(p, O.Settings(**base), cold, 21.0, True)
ee = O.optimise(p, O.Settings(**base, **el), cold, 21.0, True)
assert hp.ok and ee.ok, (hp.message, ee.message)
assert min(x["t_room"] for x in ee.steps) > min(x["t_room"] for x in hp.steps) + 0.2, \
    (min(x["t_room"] for x in hp.steps), min(x["t_room"] for x in ee.steps))
on = [x for x in ee.steps if x["q_boiler"] > 0]
assert on and all(x["source"] == "both" for x in on) and all(x["boiler_flow"] is not None for x in on)
assert all(abs(x["source_el_kwh"] - x["q_boiler"] * 0.25) < 1e-3 and x["gas_m3"] == 0 for x in on)
assert abs(ee.src_el_kwh - sum(x["source_el_kwh"] for x in ee.steps)) < 1e-6
mild = O.optimise(p, O.Settings(**base, **el), H.steps([0.30] * 48, t_out=6.0), 21.0, False)
assert mild.ok and mild.src_el_kwh == 0                            # the heat pump is cheaper whenever it can

# an airco in the room: alongside the heat pump (no parallel switch needed), no water temperature, at its COP
ac = dict(hybrid=True, source_room=True, source_elec=True, src_cop7=4.0, src_copm7=2.5, boiler_min_kw=1.0,
          boiler_max_kw=3.0)
aa = O.optimise(p, O.Settings(**base, **ac), cold, 21.0, True)
assert aa.ok and min(x["t_room"] for x in aa.steps) > min(x["t_room"] for x in hp.steps) + 0.2
on = [x for x in aa.steps if x["q_boiler"] > 0]
assert on and all(x["boiler_flow"] is None for x in on) and any(x["source"] == "both" for x in on)
cop = SP.src_cop_at(O.Settings(**ac), -15.0)
assert all(abs(x["source_el_kwh"] - x["q_boiler"] * 0.25 / cop) < 1e-3 for x in on)
# the airco's heat goes into the room, not the water: with the airco alone the planned water stays cool
alone = [x for x in aa.steps if x["source"] == "boiler"]
assert all(x["flow"] is None for x in alone)

# a pellet stove in the room on a fuel, with its own minimum on and off time (2 h = 8 steps)
ps = dict(hybrid=True, source_room=True, gas_eur_kwh=0.40 / (4.8 * 0.88), gas_kwh_m3=4.8, boiler_eff=0.88,
          boiler_min_kw=2.0, boiler_max_kw=6.0, src_min_on_steps=8, src_min_off_steps=8)
pricey = H.steps([1.20] * 64, t_out=0.0)                         # dear electricity: pellets (€0.095/kWh) pay
st_ = O.optimise(p, O.Settings(**base, **ps), pricey, 21.0, False)
assert st_.ok and st_.gas_m3 > 0, st_.message
flags = [(x.get("q_boiler") or 0) > 0 for x in st_.steps]
runs, k = [], 0
while k < len(flags):
    j = k
    while j < len(flags) and flags[j] == flags[k]:
        j += 1
    runs.append((flags[k], j - k, j == len(flags), k == 0))
    k = j
assert all(n >= 8 for v, n, last, first in runs if not last and not (first and not v)), runs
assert all(abs(x["gas_m3"] - x["q_boiler"] * 0.25 / (4.8 * 0.88)) < 1e-3 for x in st_.steps if x["q_boiler"] > 0)
# not available now (Hybrid: second heat source available now off): the plan leaves the source off
na = O.optimise(p, O.Settings(**base, **ac, source_available=False), cold, 21.0, True)
assert na.ok and all(x["q_boiler"] == 0 for x in na.steps) and na.src_el_kwh == 0
assert SP.boiler_levels(O.Settings(**base, **ac, source_available=False)) == [0.0]

print(f"sources: element {ee.src_el_kwh:.1f} kWh el (room min {min(x['t_room'] for x in ee.steps):.2f} vs "
      f"{min(x['t_room'] for x in hp.steps):.2f}), airco {aa.src_el_kwh:.1f} kWh el, pellets {st_.gas_m3:.1f} kg in "
      f"{sum(1 for v, *_ in runs if v)} runs")
print("hybrid sources tests ok")
