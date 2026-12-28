"""The drop of the room reading after the heat stops: drop_step, fit_off_drop on synthetic 5-minute data with a known
drop, and the plan (the drop as a third state; the comfort on the reading)."""
import math, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
import importlib
M = importlib.import_module("wpo.models.house_model")
from unit_fixture import DefaultUnit  # noqa: E402
F = importlib.import_module("wpo.models.fit")
O = importlib.import_module("wpo.plan.optimizer")

p = M.Params(heat_loss=0.22, thermal_mass=25.0, mass_coupling=2.7, internal_heat_gain=1.0, sun_heat_gain=0.02, sun_heat_gain_slow=-0.018, emitter_u=0.104, emitter_n=1.4, off_drop=0.25, unit=DefaultUnit(qmin=2.3, qmin_out=0.08))
# drop_step: towards −off_drop while off (1 h), back slowly while on (8 h); nothing without off_drop
d = 0.0
for _ in range(12):
    d = M.drop_step(d, True, p, 1 / 12)
assert -0.25 < d < -0.15, d                                     # 1 h off: about 63 % of 0.25
d1 = M.drop_step(d, False, p, 1.0)
assert d < d1 < d * 0.85                                         # 1 h on: recovers only a little
assert M.drop_step(-0.1, True, M.Params(), 1.0) == 0.0

# fit_off_drop: synthetic 8 days, a block of 2 h off every 12 h; the "real" room drops 0.25 K extra after each stop
rnd = random.Random(2)
rows, t, tm, sl, dd, off_for = [], 21.0, 21.0, None, 0.0, 0
for k in range(8 * 288):
    out = 5 + 3 * math.sin(k / 288 * 2 * math.pi)
    off = (k % 144) >= 120
    q = 0.0 if off else 3.4
    rows.append({"ts": 1_700_000_000 + k * 300, "room": round(t + dd + rnd.gauss(0, 0.01), 3), "out": out, "wind": 10.0,
                 "irr": 0.0, "q": q, "boiler": None})
    sl = M.smooth_irr(sl, 0.0, 1 / 12)
    t = M.room_step(p, t, q, out, 10.0, 0.0, 1 / 12, sl, tm)
    tm = M.mass_step(tm, t + dd, 1 / 12)
    dd = M.drop_step(dd, off, p, 1 / 12)
p0 = M.Params(**{**p.as_dict(), "off_drop": 0.0})
od = F.fit_off_drop(rows, p0)
print("fit_off_drop:", od)
assert od["blocks"] >= 10 and od["off_drop"] is not None and abs(od["off_drop"] - 0.25) < 0.08, od
assert od["rmse_after"] < od["rmse_before"]
assert F.fit_off_drop(rows[:400], p0)["off_drop"] is None        # too few blocks: the value in use stays
# a house without the drop (radiators only): the fit gives 0, and the plan skips the state
rows0, t, tm = [], 21.0, 21.0
for k in range(8 * 288):
    out = 5 + 3 * math.sin(k / 288 * 2 * math.pi)
    q = 0.0 if (k % 144) >= 120 else 3.4
    rows0.append({"ts": 1_700_000_000 + k * 300, "room": round(t + rnd.gauss(0, 0.03), 2), "out": out, "wind": 10.0,
                  "irr": 0.0, "q": q, "boiler": None})
    t = M.room_step(p0, t, q, out, 10.0, 0.0, 1 / 12, None, tm)
    tm = M.mass_step(tm, t, 1 / 12)
assert F.fit_off_drop(rows0, p0)["off_drop"] == 0.0

# a stove that burns for 3 h from the moment the heat stops, in every other block: its heat hides the drop unless
# fit_off_drop gets it (SourcesInFit.hours); a block with an hour in which it is not known stops there
STOVE = 2.0
rows1, stove, t, tm, sl, dd = [], {}, 21.0, 21.0, None, 0.0
T0 = 1_700_000_000 // 3600 * 3600
for k in range(8 * 288):
    out = 5 + 3 * math.sin(k / 288 * 2 * math.pi)
    off = (k % 144) >= 120
    q, kw = 0.0 if off else 3.4, STOVE if k % 288 >= 252 else 0.0
    stove[T0 // 3600 + k // 12] = kw
    rows1.append({"ts": T0 + k * 300, "room": round(t + dd + rnd.gauss(0, 0.01), 3), "out": out, "wind": 10.0,
                  "irr": 0.0, "q": q, "boiler": None})
    sl = M.smooth_irr(sl, 0.0, 1 / 12)
    t = M.room_step(p, t, q + kw, out, 10.0, 0.0, 1 / 12, sl, tm)
    tm = M.mass_step(tm, t + dd, 1 / 12)
    dd = M.drop_step(dd, off, p, 1 / 12)
without, with_ = F.fit_off_drop(rows1, p0), F.fit_off_drop(rows1, p0, other=stove)
print("with a stove: not counted", without, "counted", with_)
assert without["off_drop"] < od["off_drop"] - 0.05                                 # the fault: the stove hides (part of) the drop
assert abs(with_["off_drop"] - od["off_drop"]) < 0.02 and with_["rmse_after"] < without["rmse_after"], with_
assert F.fit_off_drop(rows, p0) == F.fit_off_drop(rows, p0, other=None)
unknown = {h: None if kw else 0.0 for h, kw in stove.items()}    # on, but its heat not known: those blocks left out
some = F.fit_off_drop(rows1, p0, other=unknown)
assert 0 < some["blocks"] < with_["blocks"] and abs(some["off_drop"] - od["off_drop"]) < 0.02, some
assert F.fit_off_drop(rows1, p0, other={})["blocks"] == 0        # no hour known

# SourcesInFit.hours: the learned kW × the share it was on, a metered source's own heat, None where it is not known
OHF = importlib.import_module("wpo.models.other_heat_fit")
burnt = [{"ts": h * 3600, "other": {"s": (1.0, None)}} for h in range(200)]                # enough on-hours to learn
sources = OHF.SourcesInFit(burnt, set(range(9)), [{"id": "s", "mode": "learned", "kind": "fuel"},
                                                  {"id": "e", "mode": "measured", "kind": "electric"}])
assert len(sources.normals()) == 1 and not sources.settle([4.0], [0.2])
hrs = [{"q": 1.0, **r} for r in (
       {"ts": 0, "other": {"s": (0.5, None), "e": (1.0, 1.5)}}, {"ts": 3600, "other": {}},
       {"ts": 7200, "other_unknown": True}, {"ts": 10800, "other": {"e": (1.0, None)}},
       {"ts": 14400, "q": None})]
assert sources.hours(hrs) == {0: 3.5, 1: 0.0, 2: None, 3: None, 4: None}
# ... a value outside its bounds is held there, as known heat, and the fit asked again
assert sources.settle([-1.0], [0.2]) and not sources.normals() and sources.hours(hrs)[0] == 1.5
assert sources.report()[0]["s"]["note"].endswith("fixed at 0 kW"), sources.report()
# ... a rejected house fit reports a metered airco whose scale was still to be learned
airco = OHF.SourcesInFit(burnt, set(range(9)), [{"id": "s", "mode": "measured", "kind": "airco"}])
assert airco.normals() == [OHF.SCALE_NORMAL] and airco.report()[0]["s"]["scale"] is None and not airco.report()[1]
assert "other_hours" not in __import__("dataclasses").asdict(F.FitResult())   # not stored with the fit

# the plan: with the drop the room reading of an off step is lower, and a long off block before an expensive
# period is less attractive
steps = [O.Step(ts=k * 900.0, dt_h=0.25, price=(0.25 if k < 8 else 1.2), t_out=5.0, wind=10.0, irr=0.0, tmin=20.5,
                target=21.0, tmax=21.5, hmin=20.0, hmax=22.0) for k in range(48)]
s = O.Settings(min_on_steps=1, min_off_steps=1)
pl0 = O.optimise(p0, s, steps, 21.0, True)
pl1 = O.optimise(p, s, steps, 21.0, True)
assert pl0.ok and pl1.ok and all("drop" in x for x in pl1.steps)
assert all(x["drop"] == 0.0 for x in pl0.steps) and any(x["drop"] < -0.05 for x in pl1.steps if x["q_set"] == 0)
print(f"plan without the drop: heat {pl0.energy_heat:.1f} kWh, cost {pl0.cost:.2f}; with: heat {pl1.energy_heat:.1f} kWh, cost {pl1.cost:.2f}")
assert pl1.energy_heat >= pl0.energy_heat - 0.5                  # the drop needs at least as much heat
# a start with the drop already under way: the plan's physics starts above the reading
pl2 = O.optimise(p, s, steps, 21.0, False, d0=-0.15)
assert pl2.ok and pl2.steps[0]["drop"] < 0
print("off drop tests ok")
