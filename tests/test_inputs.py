import importlib, sys, types, time as _t
from datetime import datetime, timedelta, time
from datetime import timezone
import os
PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from unit_fixture import DefaultUnit  # noqa: E402
const = importlib.import_module("wpo.const"); inp = importlib.import_module("wpo.plan.inputs")
opt = importlib.import_module("wpo.plan.optimizer"); model = importlib.import_module("wpo.models.house_model")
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
# ---- the other price integrations (layouts as in their source code; same layouts as the Tessera price plugin)
hrs = lambda d, n=24: [mid + timedelta(days=d, hours=i) for i in range(n)]
q15 = lambda d: [mid + timedelta(days=d, minutes=15 * i) for i in range(96)]
entsoe = {"prices_today": [{"time": str(t), "price": 0.20} for t in hrs(0)],
          "prices_tomorrow": [{"time": str(t), "price": 0.25} for t in hrs(1)],
          "prices": [{"time": str(t), "price": 0.20 if t < mid + timedelta(days=1) else 0.25} for t in hrs(0) + hrs(1)]}
pe = inp.parse_prices(entsoe, tz, now)
assert len(pe) == 48 and pe[0][0] == mid.timestamp() and pe[-1][1] - pe[-1][0] == 3600 and pe[30][2] == 0.25, pe[:2]
gespot = {"today_interval_prices": [{"time": t, "value": 0.1 + i / 1000} for i, t in enumerate(q15(0))],
          "tomorrow_interval_prices": [{"time": t, "value": 0.3} for t in q15(1)]}
pg = inp.parse_prices(gespot, tz, now)                 # datetime objects, 15-min slots
assert len(pg) == 192 and pg[-1][1] - pg[-1][0] == 900 and abs(pg[1][2] - 0.101) < 1e-9, pg[-1]
eds = {"raw_today": [{"hour": t, "price": 1.5} for t in hrs(0)], "raw_tomorrow": [{"hour": t, "price": 1.7} for t in hrs(1)],
       "forecast": [{"hour": t, "price": 9.9} for t in hrs(2)], "today_mean": 1.5}
pd = inp.parse_prices(eds, tz, now)                    # Carnot's forecast is not a price
assert len(pd) == 48 and max(v for *_, v in pd) == 1.7, len(pd)
# the sensor's unit decides whether a list is per MWh, in cents or neither (#192: spotforecast.eu in forint and koruna)
def first(value, unit):
    a = {"prices": [{"start": t.isoformat(), "end": (t + timedelta(hours=1)).isoformat(), "price": value,
                     "origin": "market"} for t in hrs(0)]}
    return round(inp.parse_prices(a | ({"unit_of_measurement": unit} if unit else {}), tz, now)[0][2], 6)
for value, unit, want in ((19.5, "HUF/kWh", 19.5), (5.1, "CZK/kWh", 5.1), (1.2, "CZK/kWh", 1.2), (2400, "CZK/MWh", 2.4),
                          (0.21, "EUR/kWh", 0.21), (80, "EUR/MWh", 0.08), (3, "EUR/MWh", 0.003), (24, "ct/kWh", 0.24),
                          (110, "öre/kWh", 1.1), (80, None, 0.08), (0.2, None, 0.2),
                          (80, "€/kWh", 0.08), (0.2, "€/MWh", 0.2), (0.2, "ct/kWh", 0.2)):   # the list in another unit
    assert first(value, unit) == want, (value, unit, first(value, unit))
# Zonneplan (zonneplan_one): forecast items with start_date and the price with tax in 0.0000001 €/kWh (Dylantje2,
# Tweakers 18 Dec 2026: "no price list found"); 15-minute slots, the ends from the next start
zp_t0 = datetime(2026, 11, 29, 0, 0, tzinfo=tz)
zp = {"forecast": [{"start_date": (zp_t0 + timedelta(minutes=15 * i)).isoformat(),
                    "price_tax_included": {"amount": 2150000 + 10000 * i}, "price_tax_excluded": {"amount": 1776860}}
                   for i in range(8)]}
pz = inp.parse_prices(zp, tz, now)
assert len(pz) == 8 and abs(pz[0][2] - 0.215) < 1e-9 and abs(pz[7][2] - 0.222) < 1e-9, pz[:2]
assert pz[0][1] - pz[0][0] == 900 and pz[7][1] - pz[7][0] == 900
# Zonneplan current electricity tariff sensor (#24, Dec 2026): the price is in electricity_price (0.0000001 €/kWh);
# it was ignored and the plan said "no price list"
zpe = {"forecast": [{"start_date": (zp_t0 + timedelta(hours=i)).isoformat(), "electricity_price": 3242775 + 1000 * i,
                     "electricity_price_excl_tax": 2134294, "tariff_group": "normal"} for i in range(3)]}
pze = inp.parse_prices(zpe, tz, now)
assert len(pze) == 3 and abs(pze[0][2] - 0.3242775) < 1e-9 and abs(pze[2][2] - 0.3244775) < 1e-9, pze
assert pze[0][1] - pze[0][0] == 3600
epex = {"data": [{"start_time": t.isoformat(), "end_time": (t + timedelta(minutes=15)).isoformat(), "price_per_kwh": 0.12}
                 for t in q15(-1) + q15(0) + q15(1)]}
px = inp.parse_prices(epex, tz, now)                   # yesterday, today and tomorrow in one list
assert len(px) == 288 and px[0][0] == (mid - timedelta(days=1)).timestamp()
print("price sources ok: ENTSO-e", len(pe), "GE-Spot", len(pg), "Energi Data Service", len(pd), "EPEX", len(px))
print("plain lists", len(plain), "slot today", plain[1][0] - plain[0][0], "tomorrow", plain[-1][1] - plain[-1][0])
fc_items = [{"datetime": (now.replace(minute=0) + timedelta(hours=h + 1)).astimezone(timezone.utc).isoformat(),
             "temperature": 5 - h * 0.1, "wind_speed": 4, "solar_irradiance": 50} for h in range(24)]
fc = [(datetime.fromisoformat(x["datetime"]).timestamp(), x["temperature"], 3.6 * x["wind_speed"], x["solar_irradiance"], None)
      for x in fc_items]
print("forecast", len(fc), "wind km/h", fc[0][2])
s = {n.key: n.default for n in const.NUMBERS}
s.update({k: time.fromisoformat(v[1]) for k, v in const.TIMES.items()})
s.update({k: v[2] for k, v in const.SELECTS.items()}); s.update({k: v[1] for k, v in const.SWITCHES.items()}); s.update(const.INTERNAL_SETTINGS)
s["horizon_h"] = 36                   # longer than the forecast: the forecast end must cut the plan
steps = inp.build_steps(now, s, prices, fc, (5.2, 14.0, None), tz)
print("steps", len(steps), "first", datetime.fromtimestamp(steps[0].ts, tz).strftime("%H:%M"),
      "last", datetime.fromtimestamp(steps[-1].ts, tz).strftime("%d %H:%M"), "price0 %.4f" % steps[0].price)
# the plan stops at the end of the hourly forecast (15:00 … 14:00 tomorrow covers until 15:00 tomorrow)
assert datetime.fromtimestamp(steps[-1].ts + steps[-1].dt_h * 3600, tz) == now.replace(minute=0) + timedelta(hours=25), steps[-1].ts
assert all(st.irr == 50 for st in steps[4:])                     # no held or invented values
longer = inp.build_steps(now, s, prices, [], (5.2, 14.0, None), tz)
assert len(longer) > len(steps)                                  # no forecast: current values held, horizon not cut
# the target with its limits, the same at every hour: 1 K below (hard) to 1 K above
assert all((st.tmin, st.target, st.tmax) == (20.5, 21.5, 22.5) for st in steps), steps[0]
assert inp.room_limits({"target_temp": 20.0, "room_below": 0.9, "comfort_style": "balanced", "comfort_range": 0.3}) == (19.1, 20.0, 21.0)
# the comfort settings of older versions
assert const.comfort_from_old({"day_min": 21.0, "night_min": 20.5, "max_temp": 22.0}) == {"target_temp": 21.5}
assert const.comfort_from_old({"day_min": 21.0}) == {}
assert [const.style_from_band(v) for v in (0.1, 0.2, 0.3, 0.4, 0.5, 2.0)] == \
    ["comfort", "comfort", "balanced", "balanced", "flexible", "flexible"]
p = model.Params(**{k.removeprefix("p_"): v for k, v in s.items() if k.startswith("p_")}, unit=DefaultUnit())
t1 = _t.time(); plan = opt.optimise(p, opt.Settings(), steps, 20.4, True); print(f"plan ok={plan.ok} {_t.time()-t1:.2f}s cost €{plan.cost:.2f} baseline €{plan.baseline_cost:.2f} starts {plan.starts}")
