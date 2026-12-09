"""The refrigerant model in the coordinator (refrigerant_live.py, shadow mode): the steady filter on history rows
(pressure units, defrost and hot-water hours out), the live comparison, the info and the store round trip."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
RF = importlib.import_module("wpo.cycle_model")
RFIT = importlib.import_module("wpo.refrigerant_fit")

base = {"ts": 0, "f": 30, "fmin": 29, "fmax": 31, "pel": 0.9, "q": 4.0, "flow": 34.0, "inlet": 31.0, "out": 5.0, "lpm": 17.0,
        "hp_p": 2000.0, "hp_p_min": 1900.0, "flow_min": 33.5, "dhw": 0.0}
rows = [dict(base), dict(base, ts=3600, hp_p=20.4, hp_p_min=19.4),          # kgf/cm² (old HeishaMon): converted
        dict(base, ts=7200, flow_min=29.0),                                   # a defrost: outlet below the inlet
        dict(base, ts=10800, dhw=1.2), dict(base, ts=14400, fmin=10),          # hot water; not running all hour
        dict(base, ts=18000, hp_p_min=300.0)]                                 # the pressure fell (a stop)
st = RFIT.steady_rows(rows, lambda irr, wind: 0.5)
assert [r["ts"] for r in st] == [0, 3600], [r["ts"] for r in st]
assert abs(st[1]["php"] - 20.4 * 98.0665) < 1e-6 and st[0]["out"] == 5.5
print("steady filter ok")


async def _run():
    saved = dict(T.src)
    T.src.update(high_pressure="sensor.hp_p", pump_speed="sensor.prpm")
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    assert c.refrig_info()["status"].startswith("off") and c.refrig_now(_t.time(), True) is None
    c.refrig_params = RF.defaults()
    assert c.settings.get("refrigerant_shadow") is False                      # off by default (experimental)
    assert c.refrig_now(_t.time(), True) is None
    await c.async_fit_refrigerant()
    assert c.refrig_info()["status"].startswith("off"), c.refrig_info()["status"]
    c.settings["refrigerant_shadow"] = True
    assert c.refrig_info()["status"] == "not fitted yet", c.refrig_info()["status"]   # on: the fit's own status
    c.refrig_env = {"f": [19, 50], "out": [-3, 12], "inlet": [26, 36], "lpm": [11, 20]}
    hass.states.set(T.src["compressor_freq"], 30); hass.states.set(T.src["inlet"], 31.0)
    hass.states.set(T.src["pump_flow"], 17.0); hass.states.set(T.src["outdoor"], 5.0)
    now = _t.time()
    m = c.refrig_now(now, True)
    assert m and 0.4 < m["power_kw"] < 2.0 and 2.0 < m["heat_kw"] < 7.0 and m["inside_envelope"], m
    assert c.refrig_now(now, False) is None
    c.refrig_track(now, True, 0.9, 4.0)
    info = c.refrig_info()
    assert info["last_hour"]["samples"] == 1 and info["last_hour"]["power_measured_kw"] == 0.9 and "params" in info
    d = c._stored()["refrigerant"]
    c2 = T.setup(T.fc)[1]; c2.refrig_load(d)
    old = {**d, "params": {k: v for k, v in d["params"].items() if k not in ("compressor_leakage_share", "friction_constant_kw", "friction_viscous_kw", "coil_ua_kw_per_k", "delta_t_sensor_offset_k")}}
    c4 = T.setup(T.fc)[1]; c4.settings["refrigerant_shadow"] = True; called = []
    async def _fake(force=False): called.append(force)
    c4.async_fit_refrigerant = _fake
    c4.refrig_track(now, False, None, None); await asyncio.sleep(0)
    c4.refrig_track(now + 60, False, None, None); await asyncio.sleep(0)
    assert called == [True], called                                            # no model while on: fit now, once an hour
    c3 = T.setup(T.fc)[1]; c3.refrig_load(old)                                 # stored before pinned parameters were added
    assert c3.refrig_params is not None and c3.refrig_params["compressor_leakage_share"] == 0.0
    assert c2.refrig_params == c.refrig_params and c2.refrig_env == c.refrig_env
    # parameters from an older setup keep their version through a save before the refit (so the refit still comes)
    RL = importlib.import_module("wpo.refrigerant_live")
    c2.refrig_load({**d, "version": RL.MODEL_VERSION - 1})
    assert c2._stored()["refrigerant"]["version"] == RL.MODEL_VERSION - 1
    c.flow_zero.add_event(now - 100, 0.95)
    assert abs(c.flow_lpm(now) - (17.0 - 0.82)) < 1e-9                       # the corrected flow everywhere
    T.src.clear(); T.src.update(saved)
    print("refrigerant shadow in the coordinator ok")

asyncio.run(_run())
