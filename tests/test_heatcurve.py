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
assert c.t_cold == -12 and c.w_cold == 41 and c.w_warm == 27 and 8 <= c.t_warm <= 10, c
assert abs(f(c.t_warm) - 26.75) < 0.5
# the cold point never below −20; no history: −20
assert HC.compute(-27.0, heat_delta=5.0, **house).t_cold == -20
assert HC.compute(None, heat_delta=5.0, **house).t_cold == -20
# a house that needs less than the floor even at the cold point: flat
flat = HC.compute(0.0, heat_delta=5.0, **{**house, "heat_loss": 0.05})
assert flat.w_cold == flat.w_warm == 27, flat
# nonsense in: nothing out
assert HC.compute(-10, heat_delta=5.0, **{**house, "heat_loss": 0.0}) is None
# the water sensors' offset: the water points on the heat pump's raw scale (true + offset), the outdoor points unchanged
co = HC.compute(-12.0, heat_delta=5.0, water_offset=2.29, **house)
assert co.t_cold == c.t_cold and co.t_warm == c.t_warm, co
assert co.w_cold == math.ceil(f(-12.0) + 2.29) == 43 and co.w_warm == round(26.75 + 2.29) == 29, co
assert HC.compute(-12.0, heat_delta=5.0, water_offset=0.0, **house) == c
flat_o = HC.compute(0.0, heat_delta=5.0, water_offset=2.29, **{**house, "heat_loss": 0.05})
assert flat_o.w_cold == flat_o.w_warm == 29 and flat_o.t_cold == flat.t_cold, flat_o
# writes: only points that moved at least 0.5 K
cur = {"outside_low": -5.0, "target_low": 35.0, "outside_high": 15.0, "target_high": 29.0}
assert HC.changes(c, cur) == {k: v for k, v in c.as_dict().items()}
assert HC.changes(c, c.as_dict()) == {}
assert HC.changes(c, {**c.as_dict(), "target_high": c.w_cold - 0.4}) == {}
assert HC.changes(c, {**c.as_dict(), "outside_low": None}) == {"outside_low": c.t_cold}
# HeishaMon's names (#52): Target_High is the water at Outside_Low (the cold point), Target_Low the floor at Outside_High
assert c.as_dict() == {"outside_low": -12.0, "target_high": 41.0, "outside_high": c.t_warm, "target_low": 27.0}, c.as_dict()
# direct mode: Target_High is the direct water target (never written); the cold point's water goes to Target_Low, where
# the fallback rules (max of the two targets) still find it; the floor is not written
assert c.as_dict(direct=True) == {"outside_low": -12.0, "target_low": 41.0, "outside_high": c.t_warm}
assert HC.changes(c, {"outside_low": -12.0, "target_low": 35.0, "outside_high": c.t_warm, "target_high": 32.0}, direct=True) == {"target_low": 41.0}
# reading any four values the way the heat pump and the fallback rules do: #52's unit on its compensation curve
b = HC.oriented({"target_high": 48, "target_low": 35, "outside_high": 5, "outside_low": -11})
assert (b.t_cold, b.w_cold, b.t_warm, b.w_warm) == (-11, 48, 5, 35), b
assert b.water_at(-15) == 48 and b.water_at(10) == 35 and abs(b.water_at(-3) - 41.5) < 1e-9
assert HC.oriented({"target_high": 35, "target_low": 48, "outside_high": 5, "outside_low": -11}) == b   # names swapped: same curve
assert HC.oriented({"target_high": 48, "target_low": None, "outside_high": 5, "outside_low": -11}) is None
assert HC.oriented(c.as_dict()) == c
# the fallback rules' curve (#52): from -20 °C whatever the weather history, a point half way (one straight line would be
# short), the floor at the warm end, on the raw scale
pts = HC.rules_points(heat_delta=5.0, **house)
assert [t for t, _w in pts] == [-20.0, float(round((-20 + c.t_warm) / 2)), c.t_warm] and pts[-1][1] == 27, pts
for t in range(-20, int(c.t_warm)):
    (x0, y0), (x1, y1) = next(s for s in zip(pts, pts[1:]) if t <= s[1][0])
    assert abs(y0 + (y1 - y0) * (t - x0) / (x1 - x0) - f(t)) < 0.6, (t, f(t))
raw = HC.rules_points(heat_delta=5.0, water_offset=2.29, **house)
assert abs(raw[0][1] - pts[0][1] - 2.29) < 0.11 and raw[-1][1] == 29, raw
assert HC.rules_points(heat_delta=5.0, **{**house, "heat_loss": 0.02}) == [(-20.0, 27.0)]
assert HC.rules_points(heat_delta=5.0, **{**house, "heat_loss": 0.0}) is None
print("heat curve tests ok")
