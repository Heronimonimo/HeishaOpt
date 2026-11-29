"""Power sources as power sensors or energy meters (HeishaMon S0)."""
import importlib, os, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
P = importlib.import_module("wpo.power"); D = importlib.import_module("wpo.discovery")

assert P.unit_kind("W") == ("power", 0.001) and P.unit_kind("kWh") == ("energy", 1.0) and P.unit_kind("Wh") == ("energy", 0.001)
# S0 meter at 1000 imp/kWh: 1.2 kW for 10 min, then off for 5 min, then 2.4 kW; readings every pulse (Wh)
pts, ts, wh = [], 0.0, 1_000_000
for kw, minutes in [(1.2, 10), (0.0, 5), (2.4, 10)]:
    end = ts + minutes * 60
    while ts < end:
        step = 3600 / (kw * 1000) if kw else 60.0
        ts += step
        wh += 1 if kw else 0
        pts.append((ts, wh / 1000))
rate = P.EnergyRate()
seen = {}
for t, kwh in pts:
    seen[int(t // 60)] = rate.update(t, kwh)
print("live kW from S0 pulses: minute 8 →", round(seen[8], 2), "| minute 13 →", round(seen[13], 2),
      "| minute 22 →", round(seen[22], 2))
assert abs(seen[8] - 1.2) < 0.05 and seen[13] < 0.05 and abs(seen[22] - 2.4) < 0.05
# meter reset (counter restarts) does not give a negative power
r2 = P.EnergyRate(); r2.update(0, 100.0); r2.update(120, 100.1); v = r2.update(240, 0.05); r2.update(400, 0.10)
assert v is None or v >= 0
hist = P.readings_to_power(pts)
assert all(kw >= 0 for _, kw in hist) and len(hist) > 10
# discovery lists S0 meters as candidates without picking one
E = D.Ent
src, notes = D.discover([E("sensor.heishamon_s0_1_watt", "aquarea", "e-s0w1"), E("sensor.heishamon_s0_1_watthourtotal", "aquarea", "e-s0t1"),
                         E("sensor.aquarea_heat_power_consumed", "aquarea", "e-x6")])
assert src["elec_power"] == "sensor.aquarea_heat_power_consumed" and "s0_1_watt" in notes["s0_meters"]
print("S0 candidates note:", notes["s0_meters"])
print("power tests ok")
