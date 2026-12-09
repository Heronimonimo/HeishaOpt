"""The fitted model in the coordinator (series_live.py, shadow mode): the shipped J model (hardware/fitted_model.yaml), the per-call converged
solver (no change to the module-wide one), the steady filter on 5-minute rows, the local level, the live comparison
and the store round trip."""
import asyncio, importlib, os, sys, time as _t
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
RF = importlib.import_module("wpo.cycle_model")
HC = importlib.import_module("wpo.hardware_config")
SL = importlib.import_module("wpo.series_live")

# the shipped fitted model covers the J monoblocs only, and every parameter is a model parameter
FM = HC.FittedModel()
assert FM.ok, FM.problems
sid, spec = FM.for_model("MDC05J3E5")
assert sid == "J" and FM.for_model("MDC07J3E5")[0] == "J" and FM.for_model("MDC07H3E5") is None and FM.for_model(None) is None
assert FM.for_model("WDG05LE5") is None                         # an L: no fitted model for its Series yet
# (parameters added since it was built, RF.OPTIONAL_PARAMS, may be missing: they default to off)
assert set(RF.PARAMS) - RF.OPTIONAL_PARAMS <= set(FM.doc["parameters"]) <= set(RF.PARAMS), set(FM.doc["parameters"]) ^ set(RF.PARAMS)
assert not spec["params"].get("subcooler_present") and not spec["params"].get("pin_volumetric_to_rated")   # the J: both off
p = {**RF.defaults(), **spec["params"]}

# the solver is chosen per parameter set: '_newton' converges, without it the relaxation steps (no module flag)
assert not hasattr(RF, "SOLVER_NEWTON")
a = RF.heating({**p, "_newton": True}, 30.0, 30.0, 15.0, 5.0, 85.0)
c = RF.heating(p, 30.0, 30.0, 15.0, 5.0, 85.0)
assert a.heat_kw > 0 and c.heat_kw > 0 and abs(a.heat_kw - c.heat_kw) / a.heat_kw < 0.02
print("per-call solver ok")

# the plan's way round: heat → (power, Hz); more heat needs more of both; the J floor sits near 19.5 Hz at low heat
pn = {**p, "_newton": True}
lo, hi = SL.power_for_heat(pn, 2.5, 33.0, 15.0, 8.0, 85.0), SL.power_for_heat(pn, 5.0, 33.0, 15.0, 8.0, 85.0)
assert lo and hi and hi[0] > lo[0] > 0.3 and hi[1] > lo[1] > 10, (lo, hi)
q20 = RF.heating(pn, 19.5, 30.0, 15.0, 8.0, 85.0).heat_kw
m = SL.power_for_heat(pn, q20, 30.0 + q20 / (RF.CW * 15.0), 15.0, 8.0, 85.0)
assert m and abs(m[1] - 19.5) < 0.3, m
# mild weather, low flow temperature: solved (the search stops at HZ_SEARCH_MAX, not 130 Hz)
for lpm in (12.0, 15.0):
    m = SL.power_for_heat(pn, 3.3, 30.0, lpm, 8.8, 85.0)
    assert m and 20.0 < m[1] < 30.0, (lpm, m)
print("power for heat ok")

# steady 5-minute periods: not running all period, a frequency jump, hot water, a defrost, the outlet jumping: out
base = {"f": 25.0, "fmin": 24.0, "fmax": 26.0, "q": 3.0, "pel": 0.7, "flow": 33.0, "inlet": 30.0, "flow_min": 32.5,
        "lpm": 15.0, "out": 5.0, "rh": 85.0, "dhw": 0.0}
rows = [dict(base, ts=i * 300) for i in range(9)]
rows[2].update(fmin=0.0); rows[3].update(fmax=40.0); rows[4].update(dhw=1.0); rows[5].update(flow_min=28.0)
rows[6].update(flow=35.0)
st = SL.steady_periods(rows, water_off=0.5)
assert [r["ts"] for r in st] == [300, 2400], [r["ts"] for r in st]     # row 0: no previous; 7: right after the jump
assert st[0]["flow"] == 32.5
print("steady filter ok")

# the level: a unit drawing 10 % more than the model → level ~1.1 (pulled toward 1 by the prior); too few: none
per = []
for i in range(60):
    q, air = 2.5 + 0.05 * i, -2.0 + 0.2 * i
    pm = SL.power_for_heat(pn, q, 33.0, 15.0, air, 85.0)
    if pm is None:
        continue
    per.append({"ts": i * 300.0, "q": q, "pel": 1.1 * pm[0], "flow": 33.0, "lpm": 15.0, "out": air, "rh": 85.0, "f": pm[1] - 1.0})
assert len(per) >= 50, len(per)
res = SL.calibrate(pn, per)
n = res["n"]
assert n == len(per) and abs(res["median_ratio"] - 1.1) < 1e-6 and abs(res["level"] - (n * 1.1 + SL.PRIOR_N) / (n + SL.PRIOR_N)) < 1e-4, res
assert abs(res["hz_bias"] - 1.0) < 1e-6 and res["by_outdoor"], res
assert SL.calibrate(pn, per[:10])["level"] is None
print("level calibration ok")


async def _run():
    hass, c = T.setup(T.fc)
    c._started = _t.time() - 3600
    SW = importlib.import_module("wpo.const").SWITCHES
    assert SW["series_shadow"][1] is True                                 # on by default: shadow only
    c.settings["series_shadow"] = True                                    # (the shared test setup turns it off)
    c.table_key = "MDC05J3E5"
    c.resolve_table = lambda: None
    assert c.series_spec()[0] == "J" and c.series_level() is None
    calls = []
    async def _fake(force=False): calls.append(force)
    c.async_calibrate_series = _fake
    now = _t.time()
    for k, v in (("compressor_freq", 25.0), ("outlet", 33.0), ("pump_flow", 15.0), ("outdoor", 5.0)):
        hass.states.set(T.src[k], v)
    c.series_track(now, True, 0.8, 3.0); await asyncio.sleep(0)
    c.series_track(now + 10, True, 0.8, 3.0); await asyncio.sleep(0)
    assert calls == [True], calls                                         # no level yet: calibrate now, at most hourly
    for _ in range(50):
        if c._series_last:
            break
        await asyncio.sleep(0.02)
    info = c.series_info()
    assert info["series"] == "J" and info["now"] and info["now"]["power_measured_kw"] == 0.8, info
    assert info["last_hour"]["minutes"] == 1 and info["last_hour"]["hz_bias"] is not None, info
    c.series_track(now + 20, True, 0.8, 3.0)                              # within a minute: not evaluated again
    assert not c._series_eval_busy
    c.series_cal = {"level": 0.95, "n": 100, "at": now}
    assert c.series_level() == 0.95
    c.series_cal = {"level": 1.6, "n": 100, "at": now}
    assert c.series_level() is None                                       # implausible: reported, not used
    c.series_cal = {"level": 0.95, "n": 100, "at": now}
    d = c._stored()["series"]
    c2 = T.setup(T.fc)[1]; c2.series_load(d)
    assert c2.series_cal == c.series_cal
    c3 = T.setup(T.fc)[1]; c3.settings["series_shadow"] = False
    assert c3.series_info()["status"].startswith("off")
    print("series shadow in the coordinator ok")

asyncio.run(_run())
