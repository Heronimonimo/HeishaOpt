"""Climate for the dashboard: days per year per daily mean °C from the Open-Meteo archive."""
import datetime as dt, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # stand-in HA, the package as "wpo"
from wpo.history import climate

q = climate.query(52.3712, 4.8934, dt.date(2026, 12, 5))
assert q["latitude"] == 52.4 and q["longitude"] == 4.9, q            # rounded like the forecast
assert q["start_date"] == "1996-07-01" and q["end_date"] == "2026-06-30", q
assert climate.query(52.4, 4.9, dt.date(2026, 3, 1))["end_date"] == "2025-06-30"
assert climate.parse({}) is None and climate.parse({"daily": {"temperature_2m_mean": [1.0] * 10}}) is None
vals = [2.5] * 365 + [3.4] * 365 + [-0.5] * 365 + [None] * 3            # 2.5 → 3, -0.5 → 0 (half up)
d0 = dt.date(2020, 7, 1)
times = [(d0 + dt.timedelta(days=i)).isoformat() for i in range(len(vals))]
c = climate.parse({"daily": {"time": times, "temperature_2m_mean": vals}})
assert len(c["winter_min"]) == 3 and c["winter_min"][2] == -0.5, c["winter_min"]   # winters from July
assert climate.winter_chance(c, 0) == round(1 / 3, 3) and climate.winter_chance(c, 3) == 1.0 and climate.winter_chance(c, -1) == 0.0
assert c["years"] == 3.0 and abs(c["days"][3] - 2 * 365 / 3) < 0.5 and abs(c["days"][0] - 365 / 3) < 0.5, c
assert climate.days_per_year(c, 3) > 200 and climate.days_per_year(c, -5) == 0.0
assert climate.days_per_year({"days": {"3": 4.0}}, 3) == 4.0                # as stored (JSON keys)
assert climate.days_per_year(None, 3) is None

hass, co = T.setup(T.fc)
assert co.local_fit.heat_balance()["climate"] is None
co.forecast._clim = {**c, "loc": [52.4, 4.9], "fetched": 0}
hb = co.local_fit.heat_balance()
assert hb["climate_years"] == 3 and dict((x[0], x[2]) for x in hb["climate"])[0] == round(1 / 3, 3)
assert len(hb["climate"]) == 41 and dict((x[0], x[1]) for x in hb["climate"])[3] > 200, hb["climate"][:3]
print("climate ok")
