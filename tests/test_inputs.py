import importlib, sys, types, time as _t
from datetime import datetime, timedelta, time
from datetime import timezone
import os
PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
const = importlib.import_module("wpo.const"); inp = importlib.import_module("wpo.inputs")
opt = importlib.import_module("wpo.optimizer"); model = importlib.import_module("wpo.model")
tz = timezone(timedelta(hours=1))
now = datetime(2026, 11, 29, 14, 7, tzinfo=tz)
mid = datetime(2026, 11, 29, tzinfo=tz)
# HACS nordpool style, 15 min, €/MWh to test unit conversion; tomorrow included
raw = lambda d: [{"start": (mid + timedelta(days=d, minutes=15 * i)).isoformat(),
                  "end": (mid + timedelta(days=d, minutes=15 * (i + 1))).isoformat(),
                  "value": 80 + (60 if 68 <= i < 84 else 0) - (40 if 8 <= i < 20 else 0)} for i in range(96)]
prices = inp.parse_prices({"raw_today": raw(0), "raw_tomorrow": raw(1)}, tz, now)
print("prices", len(prices), "first", prices[0][2], "€/kWh")
plain = inp.parse_prices({"today": [0.2] * 24, "tomorrow": [0.3] * 96}, tz, now)
print("plain lists", len(plain), "slot today", plain[1][0] - plain[0][0], "tomorrow", plain[-1][1] - plain[-1][0])
fc_items = [{"datetime": (now.replace(minute=0) + timedelta(hours=h + 1)).astimezone(timezone.utc).isoformat(),
             "temperature": 5 - h * 0.1, "wind_speed": 4, "solar_irradiance": 50} for h in range(24)]
fc = inp.parse_forecast(fc_items, "m/s")
print("forecast", len(fc), "wind km/h", fc[0][2])
s = {n.key: n.default for n in const.NUMBERS}
s.update({k: time.fromisoformat(v[1]) for k, v in const.TIMES.items()})
s.update({k: v[2] for k, v in const.SELECTS.items()}); s.update({k: v[1] for k, v in const.SWITCHES.items()})
s["horizon_h"] = 36                   # longer than the forecast: the forecast end must cut the plan
steps = inp.build_steps(now, s, prices, fc, (5.2, 14.0, None), tz, const.PERIODS)
print("steps", len(steps), "first", datetime.fromtimestamp(steps[0].ts, tz).strftime("%H:%M"),
      "last", datetime.fromtimestamp(steps[-1].ts, tz).strftime("%d %H:%M"), "price0 %.4f" % steps[0].price)
# the plan stops at the end of the hourly forecast (15:00 … 14:00 tomorrow covers until 15:00 tomorrow)
assert datetime.fromtimestamp(steps[-1].ts + steps[-1].dt_h * 3600, tz) == now.replace(minute=0) + timedelta(hours=25), steps[-1].ts
assert all(st.irr == 50 for st in steps[4:])                     # no held or invented values
longer = inp.build_steps(now, s, prices, [], (5.2, 14.0, None), tz, const.PERIODS)
assert len(longer) > len(steps)                                  # no forecast: current values held, horizon not cut
for hh in ["14:00", "17:00", "23:00", "03:00", "06:00", "09:00"]:
    st = next(x for x in steps if datetime.fromtimestamp(x.ts + x.dt_h * 3600, tz).strftime("%H:%M") == hh)
    print(f"  band at {hh}: {st.hmin}/{st.tmin}/{st.target}/{st.tmax}/{st.hmax}")
    night = hh in ("23:00", "03:00")      # the band at the END of each step: the step ending at 06:00 already has the day target
    # target 21.5, free ±0.3, hard ±0.5; at night the lower side drops 0.5; the reference is the soft minimum
    want = (20.5, 20.7, 20.7, 21.8, 22.0) if night else (21.0, 21.2, 21.2, 21.8, 22.0)
    assert (st.hmin, st.tmin, st.target, st.tmax, st.hmax) == want, (hh, st)
# the old day/night minimum and maximum convert into the same limits
assert const.comfort_from_old({"day_min": 21.0, "night_min": 20.5, "max_temp": 22.0}) == \
    {"target_temp": 21.5, "hard_band": 0.5, "soft_band": 0.3, "night_reduction": 0.5}
assert const.comfort_from_old({"day_min": 21.0}) == {}
p = model.Params(**{k.removeprefix("p_"): v for k, v in s.items() if k.startswith("p_")})
t1 = _t.time(); plan = opt.optimise(p, opt.Settings(), steps, 20.4, True); print(f"plan ok={plan.ok} {_t.time()-t1:.2f}s cost €{plan.cost:.2f} baseline €{plan.baseline_cost:.2f} starts {plan.starts}")
