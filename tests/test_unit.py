"""The heat pump on this unit (heatpump/unit_live.py): the fitted model the plan's way round (heat → power, Hz), the update in the
coordinator (no unit level factor: ADR-0009), the live comparison of the map with the measurements and the store
round trip (the usual pump flow; the old "unit_factors" key still loads)."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
from unit_fixture import DefaultUnit
SL = importlib.import_module("wpo.heatpump.unit_live")

# the plan's way round: heat → (power incl. pump and electronics, Hz); more heat needs more of both
u = DefaultUnit()
lo, hi = SL.power_for_heat(u, 2.5, 33.0, 15.0, 8.0, 85.0), SL.power_for_heat(u, 5.0, 33.0, 15.0, 8.0, 85.0)
assert lo and hi and hi[0] > lo[0] > 0.3 and hi[1] > lo[1] > 10, (lo, hi)
# #67: the map's heat at the measured frequency next to the electricity for the measured heat
m = SL.map_at_measured(u, 2.5, 33.0, 15.0, 8.0, 85.0, 30.0)
assert m and m[0] == lo[0] and m[1] == lo[1] and abs(m[2] - u.heat(30.0, 8.0, 33.0, 85.0)) < 1e-9, (m, lo)
print("power for heat ok")

for gone in ("steady_own", "steady_recorder", "heat_daily", "defrost_daily", "heat_factor", "defrost_factor",
             "history_rows", "outdoor_offset"):
    assert not hasattr(SL, gone), gone                                   # no unit level factors (ADR-0009)

# ------------------------------------------------------------------------------- in the coordinator
async def _run():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    # the tank targets in use: no higher than the Model heats the tank to by itself (H 51 °C, J 52 °C; None: not known)
    before = dict(c.settings)
    for code, high in (("MDC05H3E5", 51), ("MDC05J3E5", 52), ("none", 53)):
        c.settings.update(hp_model=code, tank_target_normal=48.0, tank_target_max=53.0)
        c.local_fit._resolve_model()
        assert (c.settings["tank_target_normal"], c.settings["tank_target_max"]) == (48, high), code
    c.settings.update(before)
    # The model known only after the start (HeishaMon loaded later): resolve_model starts the unit update at once
    calls = []
    real_update = c.unit_map.async_update_unit

    async def _upd(force=False):
        calls.append(force)
    c.unit_map.async_update_unit = _upd
    c.local_fit.model_code = None
    c.local_fit._resolve_model = lambda: setattr(c.local_fit, "model_code", "MDC05J3E5")
    c.local_fit.resolve_model()
    await asyncio.sleep(0)
    assert calls == [True], calls
    c.local_fit.resolve_model()                                     # no change: no second update
    await asyncio.sleep(0)
    assert calls == [True], calls
    c.unit_map.async_update_unit = real_update
    print("unit update started when the model becomes known after the start ok")
    c.local_fit.resolve_model = lambda: None
    c.local_fit._resolve_model = lambda: None
    assert not hasattr(c, "unit_heat_factor") and not hasattr(c, "fitted_spec")
    now = _t.time()
    await c.unit_map.async_update_unit(force=True)
    assert c.unit_map._unit_note == "Model MDC05J3E5", c.unit_map._unit_note
    # the live comparison: the map run for the measured heat
    for k, v in (("compressor_freq", 25.0), ("outlet", 33.0), ("pump_flow", 15.0), ("outdoor_hp", 5.0)):
        hass.states.set(T.src[k], v)
    c.unit_map._unit_at = now
    c.unit_map.unit_map_track(now, True, 0.8, 3.0); await asyncio.sleep(0)
    for _ in range(50):
        if c.unit_map._track_last:
            break
        await asyncio.sleep(0.02)
    info = c.unit_map.unit_map_info()
    assert info["model"] == "MDC05J3E5" and info["series"] == "J" and info["now"] and info["now"]["power_measured_kw"] == 0.8, info
    assert info["last_hour"]["minutes"] == 1
    c.unit_map.unit_map_track(now + 20, True, 0.8, 3.0)                              # within a minute: not evaluated again
    assert not c.unit_map._track_busy
    # the store round trip: the usual pump flow (an old store's outdoor offset or grid is ignored)
    c.usual_lpm = 14.2
    d = c._stored()["unit"]
    c2 = T.setup(T.fc)[1]; c2.unit_map.unit_load(d)
    assert c2.usual_lpm == 14.2 and c2.unit_map._usual_lpm() == 14.2 and set(d) == {"lpm"}, d
    c2.unit_map.unit_load({"offset": {"value": -3.0}, "grid": {"x": 1}})
    assert c2.usual_lpm == 14.2 and not hasattr(c2, "unit_offset")
    print("unit update, live comparison and store in the coordinator ok")

asyncio.run(_run())
