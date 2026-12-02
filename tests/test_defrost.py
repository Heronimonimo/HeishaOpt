"""What remains of the defrost handling: net heat, the ΔT sensor offset, defrost hours from the
hourly statistics (left out of the COP fit and the start-up profile) and the manual's deice rule."""
import importlib, math, os, random, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
D = importlib.import_module("wpo.defrost")
random.seed(11)

# net heat: flow × cp × ΔT, negative while defrosting
assert abs(D.net_heat_kw(15, 30, 25) - 15 / 60 * 4.186 * 5) < 1e-9 and D.net_heat_kw(15, 20, 24) < 0
assert D.net_heat_kw(None, 30, 25) is None

# ΔT sensor offset: outlet reads 0.25 K high; learned while the pump runs with the compressor off
off = D.DeltaTOffset()
for k in range(12 * 60):
    off.sample(k * 60.0, 14.0, 24.25 + random.gauss(0, 0.02), 24.0, False, False)
idle = D.net_heat_kw(14, 24.25, 24.0, off.offset)
dfr = D.net_heat_kw(22, 21.0, 25.0, off.offset)
print(f"offset learned {off.offset:.3f} K (true 0.25) over {off.hours:.1f} h; idle heat {idle:.3f} kW; defrost heat {dfr:.2f} kW")
assert abs(off.offset - 0.25) < 0.02 and abs(idle) < 0.03 and dfr < -6

# defrost hours in hourly statistics: running most of the hour, lowest outlet well below the inlet
rows = [dict(ts=h * 3600, f=28.0, fmin=0 if h % 5 == 0 else 20, inlet=25.0, flow_min=19.0 if h % 5 == 0 else 26.0)
        for h in range(100)]
rows += [dict(ts=200 * 3600, f=3.0, fmin=0, inlet=25.0, flow_min=19.0)]          # mostly off: a stop, not a defrost
dh = D.defrost_hours(rows)
assert dh == {h for h in range(100) if h % 5 == 0}, sorted(dh)[:5]

# the manual's deice line (read from the graph): −26 below −20, −10 + 0.8·T between, −6 above +5
for t, want in ((-30, -26.0), (-20, -26.0), (0, -10.0), (2.5, -8.0), (5, -6.0), (12, -6.0)):
    assert abs(D.deice_line(t) - want) < 1e-9, (t, D.deice_line(t))
assert D.DEICE_HEAT_MIN == 35.0 and D.DEICE_BELOW_MIN == 3.0
print("defrost helper tests ok")
