"""The heating curve from the House model (models/heat_curve.py, step 7): the cold point at the coldest local outdoor
temperature (floor −20 °C) with the needed flow, the warm point where the needed flow reaches room + Heat_Delta + 0.5,
whole degrees, only points that move at least 0.5 K are written."""
import importlib, math, os, sys, types
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
HC = importlib.import_module("wpo.models.heat_curve")

# the developer's house: heat loss 0.233 kW/K, gains 1.1 kW, room 21.25, emitters U 0.267 n 1.2, 10.5 l/min
house = dict(heat_loss=0.233, gain=1.1, room=21.25, u=0.267, n=1.2, lpm=10.5)
f = lambda t: HC.needed_flow(t, **house)
for t, want in ((-10, 39.2), (0, 33.1), (10, 26.6)):
    assert abs(f(t) - want) < 0.15, (t, f(t))
c = HC.compute(-12.0, heat_delta=5.0, **house)
print("curve:", c)
assert c.outside_low == -12 and c.target_low == 41 and c.target_high == 27 and 8 <= c.outside_high <= 10, c
assert abs(f(c.outside_high) - 26.75) < 0.5
# the cold point never below −20; no history: −20
assert HC.compute(-27.0, heat_delta=5.0, **house).outside_low == -20
assert HC.compute(None, heat_delta=5.0, **house).outside_low == -20
# a house that needs less than the floor even at the cold point: flat
flat = HC.compute(0.0, heat_delta=5.0, **{**house, "heat_loss": 0.05})
assert flat.target_low == flat.target_high == 27, flat
# nonsense in: nothing out
assert HC.compute(-10, heat_delta=5.0, **{**house, "heat_loss": 0.0}) is None
# the water sensors' offset: the water points on the heat pump's raw scale (true + offset), the outdoor points unchanged
co = HC.compute(-12.0, heat_delta=5.0, water_offset=2.29, **house)
assert co.outside_low == c.outside_low and co.outside_high == c.outside_high, co
assert co.target_low == math.ceil(f(-12.0) + 2.29) == 43 and co.target_high == round(26.75 + 2.29) == 29, co
assert HC.compute(-12.0, heat_delta=5.0, water_offset=0.0, **house) == c
flat_o = HC.compute(0.0, heat_delta=5.0, water_offset=2.29, **{**house, "heat_loss": 0.05})
assert flat_o.target_low == flat_o.target_high == 29 and flat_o.outside_low == flat.outside_low, flat_o
# writes: only points that moved at least 0.5 K
cur = {"outside_low": -5.0, "target_low": 35.0, "outside_high": 15.0, "target_high": 29.0}
assert HC.changes(c, cur) == {k: v for k, v in c.as_dict().items()}
assert HC.changes(c, c.as_dict()) == {}
assert HC.changes(c, {**c.as_dict(), "target_low": c.target_low - 0.4}) == {}
assert HC.changes(c, {**c.as_dict(), "outside_low": None}) == {"outside_low": c.outside_low}
print("heat curve tests ok")
