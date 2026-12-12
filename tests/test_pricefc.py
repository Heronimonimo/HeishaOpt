"""Price forecast: parsing, level correction against known prices, extension past the last known price."""
import importlib, os, sys, types
from datetime import datetime, timedelta, timezone
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
const = importlib.import_module("wpo.const"); inp = importlib.import_module("wpo.plan.inputs")
pfc = importlib.import_module("wpo.plan.price_forecast")

tz = timezone(timedelta(hours=1))
mid = datetime(2026, 12, 1, tzinfo=tz)
data = {"unit": "EUR/MWh", "forecasts": [
    {"time": (mid + timedelta(hours=h)).isoformat(), "predicted": 150.0 + h} for h in range(48)]}
fc = pfc.parse(data)
assert len(fc) == 48 and abs(fc[0][2] - 0.150) < 1e-9 and fc[1][0] - fc[0][0] == 3600

# known: today in 15-min slots; the forecast covers today and tomorrow and is used as it is (an absolute
# forecast, no level shift), only after the last known price
t0 = mid.timestamp()
known = [(t0 + i * 900, t0 + (i + 1) * 900, 0.150 + (i // 4) / 1000 + 0.02) for i in range(96)]
ext, known_end = pfc.extend(known, fc)
assert known_end == t0 + 86400
extra = ext[len(known):]
assert len(extra) == 24 and extra[0][0] == known_end and abs(extra[0][2] - 0.174) < 1e-9, extra[0]
assert pfc.extend([], fc) == ([], 0.0)

# a price sensor with taxes (*Price already includes tax and VAT* on): the forecast gets them too
incl = lambda v: (v + 0.02 + 0.1016) * 1.21
ext2, _ = pfc.extend(known, fc, incl)
assert abs(ext2[len(known)][2] - incl(0.174)) < 1e-9, ext2[len(known)]

# steps carry the flag
s = {k: v[2] for k, v in const.SELECTS.items()}
s.update({n.key: n.default for n in const.NUMBERS}); s.update({k: v[1] for k, v in const.SWITCHES.items()}); s.update(const.INTERNAL_SETTINGS)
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
