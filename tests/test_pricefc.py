"""Price forecast: parsing, level correction against known prices, extension past the last known price."""
import importlib, os, sys, types
from datetime import datetime, timedelta, timezone
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
const = importlib.import_module("wpo.const"); inp = importlib.import_module("wpo.inputs")
pfc = importlib.import_module("wpo.pricefc")

tz = timezone(timedelta(hours=1))
mid = datetime(2026, 12, 1, tzinfo=tz)
data = {"unit": "EUR/MWh", "forecasts": [
    {"time": (mid + timedelta(hours=h)).isoformat(), "predicted": 150.0 + h} for h in range(48)]}
fc = pfc.parse(data)
assert len(fc) == 48 and abs(fc[0][2] - 0.150) < 1e-9 and fc[1][0] - fc[0][0] == 3600

# known: today in 15-min slots, 2 ct above the forecast (e.g. fixed costs in the sensor)
t0 = mid.timestamp()
known = [(t0 + i * 900, t0 + (i + 1) * 900, 0.150 + (i // 4) / 1000 + 0.02) for i in range(96)]
ext, known_end, shift = pfc.extend(known, fc)
assert known_end == t0 + 86400 and abs(shift - 0.02) < 1e-9, shift
extra = ext[len(known):]
assert len(extra) == 24 and extra[0][0] == known_end and abs(extra[0][2] - (0.174 + 0.02)) < 1e-9

# too little overlap: no shift
_, _, s2 = pfc.extend(known[-8:], fc)
assert s2 == 0.0
assert pfc.extend([], fc) == ([], 0.0, 0.0)

# steps carry the flag
s = {k: v[2] for k, v in const.SELECTS.items()}
s.update({n.key: n.default for n in const.NUMBERS}); s.update({k: v[1] for k, v in const.SWITCHES.items()})
s["horizon_h"] = 36
for k, v in const.TIMES.items() if hasattr(const, "TIMES") else []:
    s[k] = v[1]
now = mid + timedelta(hours=14)
wx = [(t0 + h * 3600, 5.0, 10.0, 0.0) for h in range(72)]
steps = inp.build_steps(now, s, ext, wx, (5.0, 10.0, None), tz, const.PERIODS, known_end)
assert len(steps) == 34 * 4, len(steps)          # the forecast ends at 48 h
assert not steps[0].price_est and steps[-1].price_est
assert sum(st.price_est for st in steps) == 24 * 4
print("ok")
