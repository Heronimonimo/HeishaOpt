"""Tariff (tariff.py): fixed and two-rate prices per plan step without a price sensor, on the local clock across
midnight and both DST changes, weekends and public holidays; the settings in the config entry (an install without
them stays dynamic); the measured saving with a fixed price (kWh saved, € = kWh × price)."""
import importlib
import os
import sys
import types
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
import ha_stub  # noqa: E402

ha_stub.install()
pkg = types.ModuleType("wpo")
pkg.__path__ = [os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")]
sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only unit maps)
T = importlib.import_module("wpo.tariff")
K = importlib.import_module("wpo.const")
I = importlib.import_module("wpo.inputs")
S = importlib.import_module("wpo.saving")
O = importlib.import_module("wpo.optimizer")
M = importlib.import_module("wpo.model")
MH = importlib.import_module("wpo.measured_history")
HT = importlib.import_module("wpo.reference_tables")

TZ = ZoneInfo("Europe/Amsterdam")
DEF = {k: v for k, v in K.entry_setting_defaults().items() if k in T.KEYS}   # the tariff part (step 8: all entry settings)

# ---------------------------------------------------------------- settings: defaults, entry values, migration
assert set(T.KEYS) == set(DEF) and set(T.KEYS) <= set(K.ENTRY_SETTING_KEYS), (DEF, T.KEYS)   # with the other setup / Configure settings (step 8)
assert T.OPT_SETTINGS == K.OPT_SETTINGS == "settings"
assert DEF["tariff"] == "dynamic" and DEF["tariff_offpeak_start"] == "23:00" and DEF["tariff_offpeak_end"] == "07:00"
old = T.entry_values({"room": "sensor.room", "price": "sensor.nordpool"}, DEF)        # an install from before
assert old == DEF and T.is_dynamic(old), old
assert T.entry_values(None, DEF)["tariff"] == "dynamic"
st = T.entry_values({"settings": {"tariff": "two_rate", "tariff_price": "0.31", "tariff_offpeak_price": 0.24,
                                  "tariff_offpeak_start": "22:00:00", "tariff_offpeak_end": time(6, 0),
                                  "tariff_offpeak_weekend": "off", "tariff_offpeak_holidays": True,
                                  "tariff_offpeak2_start": "nonsense", "unrelated": 1}}, DEF)
assert st["tariff"] == "two_rate" and st["tariff_price"] == 0.31 and st["tariff_offpeak_price"] == 0.24, st
assert st["tariff_offpeak_start"] == "22:00" and st["tariff_offpeak_end"] == "06:00", st
assert st["tariff_offpeak_weekend"] is False and st["tariff_offpeak_holidays"] is True
assert st["tariff_offpeak2_start"] == "00:00" and "unrelated" not in st                 # invalid: the default
assert T.entry_values({"settings": {"tariff": "spot"}}, DEF)["tariff"] == "dynamic"    # unknown kind: dynamic
assert T.check("tariff_price", 9.0) == 2.0 and T.check("tariff_price", float("nan")) is None
# the setup / options flow writes the tariff into options["settings"], keeping the sources and other settings
opts = T.with_values({"room": "sensor.room", "settings": {"other": 1}},
                     {"tariff": "fixed", "tariff_price": 0.28, "tariff_offpeak_end": "07:30:00", "room": "x"})
assert opts["room"] == "sensor.room" and opts["settings"] == {"other": 1, "tariff": "fixed", "tariff_price": 0.28,
                                                              "tariff_offpeak_end": "07:30"}, opts
# the price sensor is required only with a dynamic tariff
req = ["room", "price", "weather"]
assert T.missing_sources(req, {"room": "a", "weather": "b"}, {"tariff": "dynamic"}) == ["price"]
assert T.missing_sources(req, {"room": "a", "weather": "b"}, {"tariff": "fixed"}) == []
assert T.missing_sources(req, {"room": "a"}, {"tariff": "two_rate"}) == ["weather"]
assert T.missing_sources(req, {"room": "a", "weather": "b"}, {}) == ["price"]           # none set: dynamic
print("settings ok")

# ---------------------------------------------------------------- fixed: every step the same, all-in like a sensor price
BASE = {n.key: n.default for n in K.NUMBERS}
BASE.update({k: v[2] for k, v in K.SELECTS.items()})
BASE.update({k: v[1] for k, v in K.SWITCHES.items()})
BASE.update({k: time.fromisoformat(v[1]) for k, v in K.TIMES.items()})
BASE.update(K.INTERNAL_SETTINGS)
BASE.update(DEF)
fixed = {**BASE, "tariff": "fixed", "tariff_price": 0.20}
now = datetime(2026, 12, 9, 14, 3, tzinfo=TZ)
ps = T.prices(fixed, TZ, now.timestamp() - 3600, now.timestamp() + 48 * 3600)
assert ps and all(v == 0.20 for _, _, v in ps) and all(b - a == 900 for a, b, _ in ps)
assert T.prices(BASE, TZ, now.timestamp(), now.timestamp() + 3600) == []                 # dynamic: none
fc = [(now.timestamp() + h * 3600, 5.0, 10.0, 0.0, 85.0) for h in range(-1, 60)]
steps = I.build_steps(now, fixed, ps, fc, (5.0, 10.0, 0.0, 85.0), TZ, K.PERIODS)
assert len(steps) == 48 * 4, len(steps)                                                 # the full horizon, no sensor
allin = (0.20 + BASE["markup"] + BASE["energy_tax"]) * (1 + BASE["vat"] / 100)
assert all(abs(s.price - allin) < 1e-12 and not s.price_est for s in steps)            # tax, markup, VAT as for dynamic
incl = I.build_steps(now, {**fixed, "price_incl": True}, ps, fc, (5.0, 10.0, 0.0, 85.0), TZ, K.PERIODS)
assert all(s.price == 0.20 for s in incl)
assert "fixed tariff" in T.describe(fixed)
print("fixed ok")

# ---------------------------------------------------------------- two-rate: the local clock, across midnight and DST
nl = {**BASE, "tariff": "two_rate", "tariff_price": 0.30, "tariff_offpeak_price": 0.20}   # 23:00-07:00 + weekend


def local_price(s, d, hh, mm=0, hol=None):
    ts = datetime.combine(d, time(hh, mm), TZ).timestamp()
    return dict((a, v) for a, _, v in T.prices(s, TZ, ts, ts + 1, hol))[ts]


wed = date(2026, 12, 9)
assert [local_price(nl, wed, h) for h in (6, 7, 12, 22, 23)] == [0.20, 0.30, 0.30, 0.30, 0.20]
assert local_price(nl, wed, 22, 45) == 0.30 and local_price(nl, wed, 6, 45) == 0.20
assert local_price(nl, date(2026, 12, 12), 12) == 0.20                                   # Saturday
assert local_price({**nl, "tariff_offpeak_weekend": False}, date(2026, 12, 12), 12) == 0.30
# the plan's steps across midnight: off-peak from 23:00 until 07:00 local, step by step
t0 = datetime(2026, 12, 9, 21, 0, tzinfo=TZ)
pl = T.prices(nl, TZ, t0.timestamp(), t0.timestamp() + 12 * 3600)
off = [datetime.fromtimestamp(a, TZ).strftime("%H:%M") for a, _, v in pl if v == 0.20]
assert off[0] == "23:00" and off[-1] == "06:45" and len(off) == 32, off
# spring forward (29 Mar 2026, 02:00 → 03:00): 92 slots that day; off-peak still ends at 07:00 local (05:00 UTC)
d0, d1 = S.day_bounds(date(2026, 3, 29), TZ)
sp = T.prices(nl, TZ, d0, d1)
assert len(sp) == 92, len(sp)
sun_off = [datetime.fromtimestamp(a, TZ).strftime("%H:%M") for a, _, v in sp if v == 0.20]
assert len(sun_off) == 92                                                                # a Sunday: all off-peak
mon = date(2026, 3, 30)
assert local_price(nl, mon, 6, 45) == 0.20 and local_price(nl, mon, 7) == 0.30
assert datetime.combine(mon, time(7), TZ).astimezone(ZoneInfo("UTC")).hour == 5          # summer time
# fall back (25 Oct 2026, 03:00 → 02:00): 100 slots; a weekday window across that night stays on the clock
d0, d1 = S.day_bounds(date(2026, 10, 25), TZ)
fb = T.prices({**nl, "tariff_offpeak_weekend": False}, TZ, d0, d1)
assert len(fb) == 100, len(fb)
n_off = sum(1 for _, _, v in fb if v == 0.20)
assert n_off == (8 + 1) * 4, n_off                    # 00:00-07:00 (8 h with the repeated hour) + 23:00-24:00
assert all(v == 0.20 for a, _, v in fb if datetime.fromtimestamp(a, TZ).hour in (1, 2))  # both 02:xx hours
# a second window (FR heures creuses 12:30-14:30 + 22:30-06:30) and a window that does not cross midnight
fr = {**nl, "tariff_offpeak_weekend": False, "tariff_offpeak_start": "22:30", "tariff_offpeak_end": "06:30",
      "tariff_offpeak2_start": "12:30", "tariff_offpeak2_end": "14:30"}
assert [local_price(fr, wed, h, m) for h, m in ((12, 15), (12, 30), (14, 15), (14, 30), (22, 15), (22, 30), (6, 15))] \
    == [0.30, 0.20, 0.20, 0.30, 0.30, 0.20, 0.20]
assert T.windows(fr) == [(1350.0, 390.0), (750.0, 870.0)]
# the plan steps carry the tariff's price per step (all-in)
steps = I.build_steps(t0, {**nl, "price_incl": True}, pl, [(t0.timestamp() + h * 3600, 3.0, 10.0, 0.0, 85.0)
                                                           for h in range(-1, 14)], (3.0, 10.0, 0.0, 85.0), TZ, K.PERIODS)
by = {datetime.fromtimestamp(s.ts, TZ).strftime("%H:%M"): s.price for s in steps}
assert by["22:45"] == 0.30 and by["23:00"] == 0.20 and by["06:45"] == 0.20 and by["07:00"] == 0.30, by
print("two-rate ok")

# ---------------------------------------------------------------- public holidays (NL built in; `holidays` if present)
assert T._easter(2026) == date(2026, 4, 5) and T._easter(2027) == date(2027, 3, 28) and T._easter(2025) == date(2025, 4, 20)
h26 = T.nl_holidays(2026)
assert h26 == {date(2026, 1, 1), date(2026, 4, 6), date(2026, 4, 27), date(2026, 5, 14), date(2026, 5, 25),
               date(2026, 12, 25), date(2026, 12, 26)}, sorted(h26)
assert date(2025, 4, 26) in T.nl_holidays(2025)                     # King's Day on a Sunday (27 Apr 2025): the 26th
chk = T.holiday_checker("NL")
assert chk(date(2026, 12, 25)) and chk(date(2026, 5, 14)) and not chk(date(2026, 12, 24))
hol = {**nl, "tariff_offpeak_holidays": True}
xmas = date(2026, 12, 25)                                           # a Friday
assert local_price(hol, xmas, 12, hol=chk) == 0.20 and local_price(nl, xmas, 12, hol=chk) == 0.30
assert local_price(hol, date(2026, 12, 24), 12, hol=chk) == 0.30
info = T.panel_info(hol, lambda v: v * 2, TZ, chk, datetime(2026, 12, 1, tzinfo=TZ).timestamp(),
                    datetime(2026, 12, 31, tzinfo=TZ).timestamp())
assert info["kind"] == "two_rate" and info["price"] == 0.60 and info["offpeak"] == 0.40 and info["weekend"] is True
assert info["holidays"] == ["2026-12-25", "2026-12-26"] and info["windows"] == [[1380.0, 420.0]], info
assert T.panel_info(BASE, lambda v: v, TZ, None, 0, 1) == {"kind": "dynamic", "text": "dynamic tariff"}
print("holidays ok")

# ---------------------------------------------------------------- the daily fit trigger: once a day, not every plan
pe = [T.published_end(datetime(2026, 12, 9, h, 0, tzinfo=TZ), TZ) for h in (0, 12, 13, 23)]
assert pe[0] == pe[1] == datetime(2026, 12, 10, tzinfo=TZ).timestamp()
assert pe[2] == pe[3] == datetime(2026, 12, 11, tzinfo=TZ).timestamp()
print("fit trigger ok")

# ---------------------------------------------------------------- measured saving with a fixed price: kWh saved
FI = {k: n for n, k in enumerate(MH.FIELDS)}
p = M.Params(heat_loss=0.23, heat_loss_wind=0.0, thermal_mass=25.0, mass_coupling=0.0, internal_gain=1.0,
             emitter_u=0.104, emitter_n=1.4, sun_gain=0.0, sun_gain_slow=0.0,
             unit=DefaultUnit(qmin=2.3, qmin_out=0.08, hz_kw0=0.0975, hz_kw1=0.004, hz_c=0.49, cop_part=0.2))
s = O.Settings(table=HT.TABLES["MDC05J3E5"], flow_max=50)
SET = {"target_temp": 20.9, "soft_band": 0.3, "hard_band": 1.0, "night_reduction": 0.0}
DAY = date(2026, 12, 1)
D0, D1 = S.day_bounds(DAY, TZ)


def row(ts, room, out, q, e):
    r = [None] * len(MH.FIELDS)
    r[0] = ts
    for k, v in dict(room=room, out=out, wind=0.0, irr=0.0, heat=q, elec=e, dhw=0.0, rh=85.0).items():
        r[FI[k]] = v
    return r


def day_rows(q_of, out=3.0, room=20.6):
    rows = []
    for k in range(1, 289):
        ts = D0 + k * 300
        q = q_of(ts)
        e = s.off_kw if q <= 0 else O._heat(p, s, q, room, out, 85.0, 0.0, 0.0)[2]
        rows.append(row(ts, room, out, q, e))
    return rows


price_fixed = {**BASE, "tariff": "fixed", "tariff_price": 0.25}
logged = [(a, b, I.effective_price(v, price_fixed)) for a, b, v in T.prices(price_fixed, TZ, D0, D1)]
at = S.price_lookup(logged)
steady = p.heat_loss * (20.6 - 3.0) - p.internal_gain
# run warmer in the afternoon (a different profile than the baseline's): some saving or cost
rows = day_rows(lambda ts: steady * (0.8 if datetime.fromtimestamp(ts, TZ).hour < 12 else 1.2))
rec = S.compute_day(p, s, rows, at, D0, D1, SET, TZ, 0.0)
assert rec["status"] == "ok", rec
pr = logged[0][2]
assert abs(rec["saving"] - rec["saving_kwh"] * pr) < 0.01, (rec["saving"], rec["saving_kwh"], pr)   # € = kWh × price
assert abs(rec["saving_kwh"] - (rec["baseline_kwh"] - rec["measured_kwh"] + rec["stored_heat_credit_kwh"])) < 0.02, rec
assert abs(rec["measured_cost"] - rec["measured_kwh"] * pr) < 0.01
print(f"fixed-price day: saving {rec['saving']:.3f} € = {rec['saving_kwh']:.2f} kWh × {pr:.4f} €/kWh")
# a two-rate day prices each 5-minute row by its slot; the 25-hour day is fully priced
d0, d1 = S.day_bounds(date(2026, 10, 25), TZ)
two = S.price_lookup([(a, b, I.effective_price(v, nl)) for a, b, v in T.prices(nl, TZ, d0, d1)])
assert all(two(t) is not None for t in range(int(d0), int(d1), 300))
print("saving ok")
print("tariff tests ok")
