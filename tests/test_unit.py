"""The heat pump on this unit (unit.py): the unit map the plan's way round (heat → power, Hz), the Unit outdoor offset
per hour with a jump, the update in the coordinator (no unit level factor: ADR-0009), the live comparison of the map
with the measurements and the store round trip (the old "unit_factors" key still loads)."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
from unit_fixture import DefaultUnit
SL = importlib.import_module("wpo.unit")

# the plan's way round: heat → (power incl. pump and electronics, Hz); more heat needs more of both
u = DefaultUnit()
lo, hi = SL.power_for_heat(u, 2.5, 33.0, 15.0, 8.0, 85.0), SL.power_for_heat(u, 5.0, 33.0, 15.0, 8.0, 85.0)
assert lo and hi and hi[0] > lo[0] > 0.3 and hi[1] > lo[1] > 10, (lo, hi)
print("power for heat ok")

assert SL.history_rows([[0.0] + [None] * 17])[0]["lpm"] is None
for gone in ("steady_own", "steady_recorder", "heat_daily", "defrost_daily", "heat_factor", "defrost_factor"):
    assert not hasattr(SL, gone), gone                                   # no unit level factors (ADR-0009)

DAY = 86400.0
day_of = lambda ts: f"d{int(ts // DAY):03d}"
# ------------------------------------------------------------------------------- the Unit outdoor offset
hour_of = lambda ts: int(ts % DAY // 3600)
orows = []
for d in range(20):
    for h in range(24):
        off = (-1.0 if h < 12 else 1.0) if d < 12 else (-4.0 if h < 12 else -2.0)   # a jump of −3 K on day 12
        orows.append({"ts": d * DAY + h * 3600, "out": 5.0, "hp_out": 5.0 + off, "alt": 0.0})
        orows.append({"ts": d * DAY + h * 3600 + 1800, "out": 5.0, "hp_out": 0.0, "alt": 1.0})   # alternative: apart
oo = SL.outdoor_offset(orows, day_of, hour_of, "d999")
assert oo["jump"] == "d012" and oo["days"] == 8, oo
assert oo["by_hour"] == {h: 1.0 if False else (-4.0 if h < 12 else -2.0) for h in range(24)}, oo["by_hour"]
assert oo["value"] == -3.0 and oo["alternative"] == -5.0, oo
one = SL.outdoor_offset([dict(r, hp_out=r["hp_out"] + 3.0 if r["ts"] // DAY == 15 else r["hp_out"]) for r in orows],
                        day_of, hour_of, "d999")
assert one["jump"] == "d012" and one["days"] == 8          # one odd day after the jump is not another jump
print("unit outdoor offset ok (per hour, jump, alternative sensor apart)")



# ------------------------------------------------------------------------------- in the coordinator
async def _run():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    # The model known only after the start (HeishaMon loaded later): resolve_model starts the unit update at once
    calls = []
    real_update = c.async_update_unit

    async def _upd(force=False):
        calls.append(force)
    c.async_update_unit = _upd
    c.model_code = None
    c._resolve_model = lambda: setattr(c, "model_code", "MDC05J3E5")
    c.resolve_model()
    await asyncio.sleep(0)
    assert calls == [True], calls
    c.resolve_model()                                     # no change: no second update
    await asyncio.sleep(0)
    assert calls == [True], calls
    c.async_update_unit = real_update
    print("unit update started when the model becomes known after the start ok")
    c.resolve_model = lambda: None
    c._resolve_model = lambda: None
    assert not hasattr(c, "unit_heat_factor") and not hasattr(c, "fitted_spec")
    # 12 days of own 5-minute history: the outdoor offset after the first update
    now = _t.time()
    t0 = (now // DAY - 12) * DAY
    hist = []
    for d in range(12):
        for i in range(20):
            ts = t0 + d * DAY + i * 300 + 10 * 3600
            hist.append([ts, 20.0, 3.0, 0.0, 0.0, 3.0, 0.8, 0.0, 85.0, 30.0, None, 0.0, 0, 2.0, 0.0, 33.0, 30.0, 15.0])
    c.mhist.rows = hist
    await c.async_update_unit(force=True)
    assert c.unit_outdoor_offset() == -1.0 and c.unit_offset["days"] >= 7, c._unit_note
    assert c._unit_note == "Model MDC05J3E5", c._unit_note
    # the live comparison: the map run for the measured heat
    for k, v in (("compressor_freq", 25.0), ("outlet", 33.0), ("pump_flow", 15.0), ("outdoor", 5.0)):
        hass.states.set(T.src[k], v)
    c._unit_at = now
    c.fitted_track(now, True, 0.8, 3.0); await asyncio.sleep(0)
    for _ in range(50):
        if c._track_last:
            break
        await asyncio.sleep(0.02)
    info = c.fitted_info()
    assert info["model"] == "MDC05J3E5" and info["series"] == "J" and info["now"] and info["now"]["power_measured_kw"] == 0.8, info
    assert info["last_hour"]["minutes"] == 1
    c.fitted_track(now + 20, True, 0.8, 3.0)                              # within a minute: not evaluated again
    assert not c._track_busy
    # the store round trip (the old key "unit_factors" still loads)
    d = c._stored()["unit"]
    c2 = T.setup(T.fc)[1]; c2.unit_load(d)
    assert c2.unit_offset == c.unit_offset and "daily" not in d and "grid" not in d
    c3 = T.setup(T.fc)[1]; c3.unit_load(c._stored()["unit"]); assert c3.unit_offset == c.unit_offset
    c2.unit_load({"level": 1.0, "daily": {"heat": {}}, "grid": {"x": 1}})   # an old or odd store: ignored
    print("unit outdoor offset and live comparison in the coordinator ok")

asyncio.run(_run())
