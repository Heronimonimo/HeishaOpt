"""Price forecast (EpexPredictor): parsing, the price zone, the exchange rates, extension past the last known price."""
import importlib, os, sys, types
from datetime import datetime, timedelta, timezone
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
const = importlib.import_module("wpo.const"); inp = importlib.import_module("wpo.plan.inputs")
pfc = importlib.import_module("wpo.plan.price_forecast")

tz = timezone(timedelta(hours=1))
mid = datetime(2026, 12, 1, tzinfo=tz)
iso = lambda ts: datetime.fromtimestamp(ts, tz).isoformat()
data = {"prices": [{"startsAt": iso(mid.timestamp() + i * 900), "total": 0.150 + (i // 4) / 1000} for i in range(192)],
        "knownUntil": iso(mid.timestamp() + 95 * 900)}
fc, published = pfc.parse(data)
assert published == mid.timestamp() + 86400                      # knownUntil is the last published quarter's start
assert len(fc) == 192 and abs(fc[0][2] - 0.150) < 1e-9 and fc[0][1] == fc[1][0] == fc[0][0] + 900
assert pfc.parse({}) == pfc.parse(None) == pfc.parse([]) == pfc.parse({"prices": [None, {"startsAt": "x", "total": 1}]}) == ([], 0.0)
assert len(pfc.parse({"prices": [{"startsAt": iso(900), "total": None}, {"startsAt": iso(1800), "total": 0.1}]})[0]) == 1
# tomorrow's prices are out from 13:00: fetched again until they are in
day = lambda h: mid + timedelta(hours=h)
assert not pfc.due(day(24).timestamp(), day(12.9)) and pfc.due(day(24).timestamp(), day(13)) and pfc.due(day(20).timestamp(), day(23.9))
assert not pfc.due(day(48).timestamp(), day(13)) and pfc.due(0.0, day(14))

# published prices a day late: tomorrow's not in at 13:00 the next day
assert not pfc.behind(day(24).timestamp(), day(23.9)) and not pfc.behind(day(24).timestamp(), day(36.9))
assert pfc.behind(day(24).timestamp(), day(37)) and pfc.behind(day(24).timestamp(), day(49)) and pfc.behind(0.0, day(1)) and pfc.newest_end(day(14)) == day(48).timestamp()
# which prices are kept: never older ones while the kept published ones last
n0, k1 = day(14).timestamp(), day(24).timestamp()
assert pfc.better(fc[:120], k1 + 1, fc, k1, n0) and pfc.better(fc, k1, fc, k1, n0) and not pfc.better(fc[:120], k1, fc, k1, n0)
assert not pfc.better(fc, k1 - 900, fc[:120], k1, n0) and pfc.better(fc, k1 - 900, fc[:120], k1, k1)
# quarter hours without a price: the average at that hour of the day, also in a hole; nothing missing: as they were
assert pfc.fill(fc, n0, day(48).timestamp(), tz) is fc and pfc.fill([], n0, k1, tz) == []
far = pfc.fill(fc[:60] + fc[61:], n0, day(72).timestamp(), tz)
assert len(far) == 288 and far[60][0] == fc[60][0] and all(a[1] == b[0] for a, b in zip(far, far[1:]))
assert abs(far[-1][2] - (fc[95][2] + fc[191][2]) / 2) < 1e-9 and far[192][:2] == (day(48).timestamp(), day(48).timestamp() + 900)
only = pfc.fill(fc[:4], n0, n0 + 900, tz)                       # an hour never seen: the average of all
assert abs(only[-1][2] - 0.150) < 1e-9

# the zone: the chosen one; auto by Home Assistant's country; several or none there: not known
assert pfc.ZONES == ("nl", "de", "at", "be", "fr", "es", "pt", "dk1", "dk2", "se1", "se2", "se3", "se4")
assert pfc.zone_for("dk1", "NL") == "dk1" and pfc.zone_for("auto", "DE") == pfc.zone_for("auto", "LU") == "de"
assert pfc.zone_for("auto", "DK") is None and pfc.zone_for("auto", "PL") is None and pfc.zone_for("auto", None) is None
# the setup turns it on where there are prices, in Denmark and Sweden too (the zone must be chosen there)
assert all(map(pfc.available, ("NL", "de", "FR", "DK", "SE"))) and not any(map(pfc.available, ("PL", "GB", None)))
assert pfc.available(None, "Europe/Amsterdam") and not pfc.available("PL", "Europe/Amsterdam")
assert pfc.zone_for("auto", None, "Europe/Amsterdam") == "nl" and pfc.zone_for("auto", "PL", "Europe/Amsterdam") is None
assert pfc.query("se3", day(14)) == {"region": "SE3", "unit": "EUR_PER_KWH", "startTs": "2026-11-30T00:00:00+01:00"}
rates = pfc.parse_rates("<Cube time='2026-12-23'><Cube currency='DKK' rate='7.4756'/><Cube currency='SEK' rate='11.2235'/></Cube>")
assert rates == {"DKK": 7.4756, "SEK": 11.2235} and pfc.parse_rates("") == {}

# known: today in 15-min slots; the forecast covers today and tomorrow and is used as it is (an absolute
# forecast, no level shift), only after the last known price
t0 = mid.timestamp()
known = [(t0 + i * 900, t0 + (i + 1) * 900, 0.150 + (i // 4) / 1000 + 0.02) for i in range(96)]
ext, known_end = pfc.extend(known, fc)
assert known_end == t0 + 86400
extra = ext[len(known):]
assert len(extra) == 96 and extra[0][0] == known_end and abs(extra[0][2] - 0.174) < 1e-9, extra[0]
assert pfc.extend([], fc) == ([], 0.0)
# known prices per hour (an hourly contract): the forecast per hour too, the mean of its quarters
known_h = [(t0 + i * 3600, t0 + (i + 1) * 3600, 0.2) for i in range(24)]
wavy = [(s, e, 0.10 + 0.01 * (i % 4)) for i, (s, e, _) in enumerate(fc)]
ext_h, _ = pfc.extend(known_h, wavy)
assert len(ext_h) == 48 and ext_h[24][:2] == (t0 + 86400, t0 + 90000) and abs(ext_h[24][2] - 0.115) < 1e-9, ext_h[24]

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
steps = inp.build_steps(now, s, ext, wx, (5.0, 10.0, None), tz, known_end)
assert len(steps) == 34 * 4, len(steps)          # the forecast ends at 48 h
assert not steps[0].price_est and steps[-1].price_est
assert sum(st.price_est for st in steps) == 24 * 4
print("ok")
