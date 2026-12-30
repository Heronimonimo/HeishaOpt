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
lo, hi = (SL.model_at_measured(u, q, 33.0, 15.0, 8.0, 85.0, 30.0) for q in (2.5, 5.0))
assert hi[0] > lo[0] > 0.3 and hi[1] > lo[1] > 10, (lo, hi)
# #67: the map's heat at the measured frequency next to the electricity for the measured heat
assert abs(lo[2] - u.heat(30.0, 8.0, 33.0, 85.0)) < 1e-9 and lo[2] == hi[2], (lo, hi)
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
    # The model known only after the start (HeishaMon loaded later): resolve_model loads its numbers at once
    calls = []
    real_load = c.unit_live.async_load_unit

    async def _load():
        calls.append(1)
    c.unit_live.async_load_unit = _load
    c.local_fit.model_code = None
    c.local_fit._resolve_model = lambda: setattr(c.local_fit, "model_code", "MDC05J3E5")
    c.local_fit.resolve_model()
    await asyncio.sleep(0)
    assert calls == [1], calls
    c.local_fit.resolve_model()                                     # no change: no second load
    await asyncio.sleep(0)
    assert calls == [1], calls
    c.unit_live.async_load_unit = real_load
    print("load started when the model becomes known after the start ok")
    c.local_fit.resolve_model = lambda: None
    c.local_fit._resolve_model = lambda: None
    assert not hasattr(c, "unit_heat_factor") and not hasattr(c, "fitted_spec")
    now = _t.time()
    assert c.unit_live.unit_info()["status"] == "Model MDC05J3E5"
    # the live comparison: the map run for the measured heat
    for k, v in (("compressor_freq", 25.0), ("outlet", 33.0), ("pump_flow", 15.0), ("outdoor_hp", 1.0)):
        hass.states.set(T.src[k], v)
    # without the air at the unit: no comparison, not one at the heat pump's own reading
    c.live.outdoor_air = {}
    c.unit_live.unit_track(now, True, 0.8, 3.0)
    assert not c.unit_live._track_busy and "now" not in c.unit_live.unit_info()["auxiliary_loads"]
    # the alternative sensor on: the heat pump reads 1 °C, the air is 9 °C
    c.live.outdoor_air = {"value": 9.0}
    c.unit_live.unit_track(now, True, 0.8, 3.0); await asyncio.sleep(0)
    for _ in range(50):
        if c.unit_live._track_last:
            break
        await asyncio.sleep(0.02)
    info = c.unit_live.unit_info()
    assert info["model"] == "MDC05J3E5" and info["series"] == "J" and info["now"] and info["now"]["power_measured_kw"] == 0.8, info
    assert info["last_hour"]["minutes"] == 1
    assert info["now"]["outdoor"] == 9.0, info["now"]
    aux = c.unit_live.aux_loads()
    assert info["auxiliary_loads"]["now"] == aux.info(9.0)["now"], info["auxiliary_loads"]
    c.unit_live.unit_track(now + 20, True, 0.8, 3.0)                              # within a minute: not evaluated again
    assert not c.unit_live._track_busy
    # the store round trip: the usual pump flow (an old store's outdoor offset or grid is ignored)
    c.usual_lpm, c.off_lpm = 14.2, 9.8
    d = c._stored()["unit"]
    c2 = T.setup(T.fc)[1]; c2.unit_live.load(d)
    assert c2.usual_lpm == 14.2 and c2.unit_live._usual_lpm() == 14.2 and set(d) == {"lpm", "off_lpm"}, d
    assert c2.off_lpm == 9.8
    c2.unit_live.load({"offset": {"value": -3.0}, "grid": {"x": 1}})
    assert c2.usual_lpm == 14.2 and not hasattr(c2, "unit_offset")
    print("live comparison and store in the coordinator ok")

asyncio.run(_run())
