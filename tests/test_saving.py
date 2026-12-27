"""Measured saving (history/saving.py): the plain-thermostat baseline on the actual day against the measured day.
A day run as the baseline would run saves about nothing; the same heat moved to cheap hours saves; a meter that reads
high scales both sides (Model factor); incomplete days, days with the hybrid's second source and days without a price
are marked missing with the reason; a warm day is a day without heating; day bounds follow the clock change."""
import importlib
import os
import sys
import types
from datetime import date, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
from parts_stub import flat as as_parts  # noqa: E402
import ha_stub  # noqa: E402

ha_stub.install()
pkg = types.ModuleType("wpo")
pkg.__path__ = [os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")]
sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only fitted models)
S = importlib.import_module("wpo.history.saving")
O = importlib.import_module("wpo.plan.optimizer")
SP = importlib.import_module("wpo.plan.step_physics")
M = importlib.import_module("wpo.models.house_model")
MH = importlib.import_module("wpo.history.measured_history")

TZ = ZoneInfo("Europe/Amsterdam")
I = {k: n for n, k in enumerate(MH.FIELDS)}
p = M.Params(heat_loss=0.23, heat_loss_wind=0.0, thermal_mass=25.0, mass_coupling=0.0, internal_heat_gain=1.0,
             emitter_u=0.104, emitter_n=1.4, sun_heat_gain=0.0, sun_heat_gain_slow=0.0,
             unit=DefaultUnit(qmin=2.3, qmin_out=0.08, hz_kw0=0.0975, hz_kw1=0.004, hz_c=0.49, cop_part=0.2))
s = O.Settings(flow_max=50)
SET = {"target_temp": 20.9, "soft_band": 0.3, "hard_band": 1.0, "night_reduction": 0.0}
DAY = date(2026, 12, 1)
T0, T1 = S.day_bounds(DAY, TZ)
OUT = 3.0


def row(ts, room, out, q, e, **kw):
    r = [None] * len(MH.FIELDS)
    r[0] = ts
    for k, v in dict(room=room, out=out, wind=0.0, irr=0.0, heat=q, elec=e, dhw=0.0, rh=85.0, **kw).items():
        r[I[k]] = v
    return r


def steady_q(room=20.6, out=OUT):
    return p.heat_loss * (room - out) - p.internal_heat_gain


def day_rows(q_of=lambda ts: steady_q(), meter=1.0, out=OUT, room=20.6, **kw):
    rows = []
    for k in range(1, 289):
        ts = T0 + k * 300
        q = q_of(ts)
        e = s.off_kw if q <= 0 else SP.heat_at(p, s, q, room, out, 85.0, 0.0, 0.0)[2]
        rows.append(row(ts, room, out, q, e * meter, **kw))
    return rows


flat = S.price_lookup([(T0 + h * 3600, T0 + (h + 1) * 3600, 0.30) for h in range(24)])
dear = S.price_lookup([(T0 + h * 3600, T0 + (h + 1) * 3600, 0.10 if h < 8 else 0.40) for h in range(24)])


def run(rows, price=flat, hybrid=False):
    return S.compute_day(p, s, rows, price, T0, T1, SET, TZ, 0.0, hybrid)


# the day bounds follow the clock: 24 h normally, 25 h on the last Sunday of October
assert T1 - T0 == 86400
a, b = S.day_bounds(date(2026, 10, 25), TZ)
assert b - a == 25 * 3600

# run as the baseline runs (steady room at the reference, the heat it needs, flat price): about no saving
r = run(day_rows())
assert r["status"] == "ok", r
assert abs(r["factor"] - 1.0) < 0.02, r
assert abs(r["saving"]) < 0.05 * r["measured_cost"], r
assert abs(r["room_baseline"] - 20.6) < 0.3 and r["below_kh_measured"] < 0.01, r

# a meter reading 20 % high: the Model factor takes it, the baseline is scaled along
r2 = run(day_rows(meter=1.2))
assert r2["status"] == "ok" and abs(r2["factor"] - 1.2) < 0.03, r2
assert abs(r2["baseline_cost"] - 1.2 * r["baseline_cost"]) < 0.02 * r2["baseline_cost"], (r, r2)
assert abs(r2["saving"]) < 0.05 * r2["measured_cost"], r2

# the same heat moved to the cheap night hours: a saving; the plain thermostat pays the dear hours
q0 = steady_q()
shift = lambda ts: q0 * 1.5 if ts <= T0 + 8 * 3600 else q0 * 0.75
r3 = run(day_rows(shift), price=dear)
r3b = run(day_rows(), price=dear)
assert r3["status"] == "ok" and r3["saving"] > 0.15, r3
assert r3["saving"] > r3b["saving"] + 0.15, (r3, r3b)

# the room ends warmer than the baseline's: the heat stored for tomorrow is credited
warm = day_rows()
for k, x in enumerate(warm):
    x[I["room"]] = 20.6 + 0.5 * k / len(warm)
r9 = run(warm)
assert r9["status"] == "ok" and r9["stored_heat_credit"] > 0 and r9["end_room_measured"] > r9["end_room_baseline"], r9

# a warm day: no heating on either side
r4 = run(day_rows(lambda ts: 0.0, out=21.0, room=21.0))
assert r4["status"] == "no_heating" and r4["saving"] == 0.0, r4

# incomplete day, second heat source, no price: missing, with the reason
rows = day_rows()
r5 = run(rows[::2])
assert r5["status"] == "missing" and "measured" in r5["reason"], r5
r6 = run(day_rows(boiler=3.0, bact=1.0), hybrid=True)
assert r6["status"] == "missing" and "second heat source" in r6["reason"], r6
assert run(day_rows(boiler=0.0, bact=0.0), hybrid=True)["status"] == "ok"
gap = S.price_lookup([(T0 + h * 3600, T0 + (h + 1) * 3600, 0.3) for h in range(24) if h != 13])
r7 = run(rows, price=gap)
assert r7["status"] == "missing" and r7["reason"].startswith("no price for 13:"), r7
# hot water is left out of both sides: a tank run's electricity does not count
hw = day_rows()
for x in hw[100:112]:
    x[I["dhw"]], x[I["elec"]], x[I["heat"]] = 1.0, 1.5, 0.0
r8 = run(hw)
assert r8["status"] == "ok" and r8["measured_kwh"] < r["measured_kwh"], (r8, r)

# hot water in the saving (ADR-0012 stage 3): with a ready Tank model the measured side counts the runs' electricity
# and the baseline reheats by the heat pump's own rule (the reheat delta below the Normal tank target)
TM = importlib.import_module("wpo.models.tank_model")
use = [0.0] * 24
use[7] = use[19] = 2.0
band = {"t_out": 2.5, "heat_kw": 4.0, "elec_kw": 1.33, "cop": 3.0, "hz": 40.0, "length_h": 1.0, "runs": 6}
tmodel = TM.TankModel(ok=True, loss_k=0.3, use_h=use, capacity=0.2, run_bands=[band], run_all=dict(band, t_out=None),
                      runs=6, days=7)


def tank_rows(start_h=1.0, t0=44.0):
    """A measured day with one Tank run from start_h to the Normal tank target (48 °C), the tank by the model."""
    rows = day_rows()
    t, on = t0, False
    for x in rows:
        h = ((x[0] - T0) / 3600) % 24
        on = on or start_h <= h < start_h + 0.1
        if on:
            t += 4.0 / 12 / 0.2
            x[I["dhw"]], x[I["elec"]], x[I["heat"]], x[I["dhw_pel"]] = 1.0, 0.02, 0.0, 1.33   # TOP16 ~0, TOP41 the run's
            on = t < 48.0
        t -= tmodel.fall_kh(h - 1 / 12) / 12
        x[I["tank"]], x[I["tank_delta"]] = round(t, 1), -5.0
    return rows


TK = {"model": tmodel, "target": 48.0, "mode": None}
tr = tank_rows()
# without a ready Tank model (or without one at all): exactly the old behaviour
old_rec = S.compute_day(p, s, tr, dear, T0, T1, SET, TZ, 0.0, False)
assert S.compute_day(p, s, tr, dear, T0, T1, SET, TZ, 0.0, False, tank={"model": TM.TankModel(), "target": 48.0}) == old_rec
assert S.compute_day(p, s, tr, dear, T0, T1, SET, TZ, 0.0, False, tank=None) == old_rec and "measured_tank_kwh" not in old_rec
# a flat price: the run's timing is worth nothing; the tank's end difference is credited, so about no saving from it
fa, fb = (S.compute_day(p, s, tr, flat, T0, T1, SET, TZ, 0.0, False, tank=t) for t in (None, TK))
assert fb["status"] == "ok" and abs(fb["saving"] - fa["saving"]) < 0.02, (fa, fb)
assert fb["measured_tank_kwh"] > 0 and fb["measured_kwh"] > fa["measured_kwh"] and fb["baseline_tank_runs"] >= 1, fb
# dear days, cheap nights: the measured run in the cheap night against the heat pump's own reheat in the day saves
da, db = (S.compute_day(p, s, tr, dear, T0, T1, SET, TZ, 0.0, False, tank=t) for t in (None, TK))
assert db["saving"] > da["saving"] + 0.03 and db["baseline_tank_cost"] > db["measured_tank_cost"], (da, db)
# the same run in the dear evening saves less than in the night
de = S.compute_day(p, s, tank_rows(start_h=18.0), dear, T0, T1, SET, TZ, 0.0, False, tank=TK)
assert de["saving"] < db["saving"], (db, de)

# the days to compute: the last RECOMPUTE_DAYS before today not stored, or stored missing; today not yet
stored = {"2026-12-01": {"status": "ok"}, "2026-12-02": {"status": "missing"}}
days = S.days_to_compute(stored, date(2026, 12, 4))
assert date(2026, 12, 1) not in days and days[-2:] == [date(2026, 12, 2), date(2026, 12, 3)], days
assert len(days) == S.RECOMPUTE_DAYS - 1 and days[0] == date(2026, 12, 4) - timedelta(days=S.RECOMPUTE_DAYS), days
assert S.days_to_compute({}, date(2026, 12, 30))[0] == date(2026, 12, 30) - timedelta(days=S.RECOMPUTE_DAYS)
out = S.compute_days(p, s, rows, [(T0 + h * 3600, T0 + (h + 1) * 3600, 0.3) for h in range(24)], [DAY], SET, TZ, False)
assert out["2026-12-01"]["status"] == "ok"
assert S.compute_days(None, s, rows, [], [DAY], SET, TZ, False)["2026-12-01"]["status"] == "missing"   # a failure: one day

# price units
assert S.price_value(250.0, "€/MWh") == 0.25 and S.price_value(25.0, "ct/kWh") == 0.25 and S.price_value(0.25, "€/kWh") == 0.25
assert S.price_value(250.0, None) == 0.25
assert [d["date"] for d in S.summary({"2026-12-02": {"date": "2026-12-02"}, "2026-12-01": {"date": "2026-12-01"}})] == ["2026-12-01", "2026-12-02"]
# the tracker: logs the price list, computes the days of the own history not stored yet (in the executor), keeps them
import asyncio  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402

tz = dt_util.get_default_time_zone()
yday = dt_util.now().date() - timedelta(days=1)
y0, y1 = S.day_bounds(yday, tz)
yrows = [row(y0 + k * 300, 20.6, OUT, steady_q(), SP.heat_at(p, s, steady_q(), 20.6, OUT, 85.0, 0.0, 0.0)[2])
         for k in range(1, round((y1 - y0) / 300) + 1)]


async def _rows(hass_, sources, start, end, house_heat=None, weather=None):   # the recorder's 5-minute statistics (here: yesterday)
    return [r for r in yrows if start.timestamp() < r[0] <= end.timestamp()]
S.fetch_saving_rows = _rows


class Coord:
    def __init__(self):
        as_parts(self)

    sources = {"price": "sensor.price"}
    settings = dict(SET, price_incl=True, hybrid=False)
    fit, fit_at = object(), None
    def params(self):
        return p
    def unit_model(self):
        return p.unit
    def opt_settings(self):
        return s


hass = ha_stub.Hass()
hass.data = {}
iso = lambda t: datetime.fromtimestamp(t, tz).isoformat()
hass.states.set("sensor.price", "0.3", {"prices": [{"start": iso(y0 + h * 3600), "end": iso(y0 + (h + 1) * 3600), "value": 0.3}
                                                   for h in range(round((y1 - y0) / 3600))]})


class Entry:
    entry_id = "e1"
    runtime_data = Coord()
    def async_on_unload(self, fn):
        self.unload = fn


async def tracker_run():
    t = await S.async_setup_saving(hass, Entry())
    assert t is not None and S.tracker(hass, Entry()) is t
    assert len(t.prices) >= 23, len(t.prices)
    await t.async_run()
    out = t.panel()
    dd = {d["date"]: d for d in out["days"]}
    assert dd[yday.isoformat()]["status"] == "ok" and abs(dd[yday.isoformat()]["saving"]) < 0.3, dd[yday.isoformat()]
    assert all(d["status"] == "missing" for k, d in dd.items() if k != yday.isoformat())    # no statistics those days
    for k in list(t.days):                                        # (the missing days are tried again)
        if t.days[k].get("status") == "missing":
            t.days[k] = {**t.days[k], "status": "ok"}
    await t.async_run()
    assert t.message == "up to date"
    Coord.fit = None
    t.days = {}
    await t.async_run()
    assert t.days == {} and "waiting" in t.message
asyncio.run(tracker_run())
# the fitted model at the air at the outdoor unit (the outdoor source + the local shift), as the plan: no shift is the
# same day; a shift moves the model's electricity (Model factor) and the baseline; off for the heat pump's own sensor
rows_a = day_rows()
d0, d0_off = run(rows_a), S.compute_day(p, s, rows_a, flat, T0, T1, SET, TZ, 0.0, False, air_shift=False)
assert d0 == d0_off, (d0, d0_off)
p.air_offset = 1.0
d1, d1_off = run(rows_a), S.compute_day(p, s, rows_a, flat, T0, T1, SET, TZ, 0.0, False, air_shift=False)
p.air_offset = 0.0
assert d1_off == d0 and d1 != d0, (d1, d0)
print("test_saving ok")
